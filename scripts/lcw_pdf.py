"""Blue/white print layout restored from the original verified LCW report.
The template reads the public-rule result; it never recalculates scores or edits a document.
"""
from __future__ import annotations
import html
import math
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import Any
from lcw_scoring import CONFIG


def percent(value):
    return f"{round(max(0.0,min(1.0,value))*1000)/10:.1f}%"


def render_local_pdf(path: Path, scan: dict, rows: list[dict], summary: dict, *,
                     font_candidates, section_name, report_reason, use_notice, privacy_notice, scope_text):
    # Explicitly disable optional external home/cwd customization hooks.
    for module in ("reportlab_mods","reportlab_settings"):
        sys.modules.setdefault(module,types.ModuleType(module))
    if summary["totalChars"]<=0 or sum(summary["riskChars"].values())!=summary["totalChars"] or len(rows)!=summary["fragmentCount"]:
        raise ValueError("报告缺少可分析正文或统计不一致")
    for row in rows:
        value=row["result"].styleScore
        risk=row["result"].sensitivity
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
            raise ValueError("报告片段风险或分数无效")
        expected="high" if value>=CONFIG["high"] else "medium" if value>=CONFIG["medium"] else "low"
        if risk!=expected:
            raise ValueError("报告片段风险或分数无效")
    try:
        from reportlab.lib import colors  # type: ignore
        from reportlab.lib.enums import TA_CENTER, TA_LEFT  # type: ignore
        from reportlab.lib.pagesizes import A4  # type: ignore
        from reportlab.lib.styles import ParagraphStyle  # type: ignore
        from reportlab.lib.units import mm  # type: ignore
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont  # type: ignore
        from reportlab.pdfbase import pdfmetrics  # type: ignore
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore
        from reportlab.platypus import Flowable, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on optional package
        raise RuntimeError("reportlab is required for PDF output: python -m pip install reportlab") from exc

    def register_pdf_font() -> str:
        # reportlab cannot load CFF-outline fonts (e.g. Noto Sans CJK .otf/.ttc, PingFang), so keep
        # trying candidates and fall back to the built-in STSong-Light CID font.
        for cjk_font in font_candidates():
            try:
                font_name = "AI_CHECK_CJK"
                pdfmetrics.registerFont(TTFont(font_name, cjk_font))
                pdfmetrics.registerFontFamily(font_name, normal=font_name, bold=font_name, italic=font_name, boldItalic=font_name)
                return font_name
            except Exception:
                continue
        fallback = "STSong-Light"
        pdfmetrics.registerFont(UnicodeCIDFont(fallback))
        return fallback

    score_label = "本地风格提示分"

    def risk_palette(value: float) -> tuple[str, Any, Any]:
        if value >= CONFIG["high"]:
            return "高提示", colors.HexColor("#D93025"), colors.HexColor("#FDECEC")
        if value >= CONFIG["medium"]:
            return "中提示", colors.HexColor("#B06000"), colors.HexColor("#FFF4D8")
        return "低提示", colors.HexColor("#188038"), colors.HexColor("#E6F4EA")

    class DistributionBars(Flowable):
        def __init__(self, values: list[float], height: float = 22 * mm) -> None:
            super().__init__()
            self.values = [max(0.0, min(1.0, float(value))) for value in values]
            self.height = height
            self.width = 0

        def wrap(self, avail_width: float, avail_height: float) -> tuple[float, float]:
            self.width = avail_width
            return avail_width, self.height

        def draw(self) -> None:
            pad = 6
            base_y = pad + 1
            chart_h = self.height - pad * 2 - 1
            self.canv.setFillColor(softer)
            self.canv.setStrokeColor(border)
            self.canv.roundRect(0, 0, self.width, self.height, 6, stroke=1, fill=1)
            self.canv.setStrokeColor(colors.HexColor("#E5EAF1"))
            self.canv.setLineWidth(0.5)
            self.canv.line(pad, base_y, self.width - pad, base_y)
            if not self.values:
                return
            gap = 1.2
            max_bars = max(1, int((self.width - pad * 2) / 2.6))
            step = max(1, math.ceil(len(self.values)/max_bars))
            values = [max(self.values[i:i+step]) for i in range(0, len(self.values), step)]
            available = self.width - pad * 2 - gap * max(0, len(values) - 1)
            bar_w = max(1.4, available / max(1, len(values)))
            x = pad
            for value in values:
                _, accent, _tint = risk_palette(value)
                height = max(5, value * chart_h)
                self.canv.setFillColor(accent)
                self.canv.roundRect(x, base_y, bar_w, height, 1.2, stroke=0, fill=1)
                x += bar_w + gap

    font_name = register_pdf_font()
    path.parent.mkdir(parents=True, exist_ok=True)

    page_w, page_h = A4
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=16 * mm,
        title="橘子中文写作自检报告",
        author="橘子中文写作自检",
    )

    content_width = doc.width - 12
    blue = colors.HexColor("#2563EB")
    blue_dark = colors.HexColor("#1D4ED8")
    ink = colors.HexColor("#202124")
    muted = colors.HexColor("#5F6368")
    border = colors.HexColor("#D7DEE8")
    soft = colors.HexColor("#F6F8FB")
    softer = colors.HexColor("#FBFCFE")
    red = colors.HexColor("#D93025")
    green = colors.HexColor("#188038")
    amber = colors.HexColor("#B06000")
    soft_red = colors.HexColor("#FDECEC")
    soft_amber = colors.HexColor("#FFF4D8")
    soft_green = colors.HexColor("#E6F4EA")
    soft_blue = colors.HexColor("#E8F0FE")
    soft_slate = colors.HexColor("#F8FAFC")

    base = ParagraphStyle("AICheckBase", fontName=font_name, fontSize=9.1, leading=13.0, textColor=ink, alignment=TA_LEFT, wordWrap="CJK")
    title_style = ParagraphStyle("AICheckTitle", parent=base, fontSize=19.2, leading=24, alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"), spaceAfter=1.3 * mm)
    subtitle_style = ParagraphStyle("AICheckSubtitle", parent=base, fontSize=8.7, leading=11.8, alignment=TA_LEFT, textColor=muted)
    meta_style = ParagraphStyle("AICheckMeta", parent=base, fontSize=8.6, leading=12.1, textColor=ink)
    section_style = ParagraphStyle("AICheckSection", parent=base, fontSize=11.3, leading=14.8, textColor=colors.HexColor("#0F172A"))
    metric_value_style = ParagraphStyle("AICheckMetricValue", parent=base, fontSize=16, leading=18.5, alignment=TA_CENTER, textColor=red)
    metric_label_style = ParagraphStyle("AICheckMetricLabel", parent=base, fontSize=7.5, leading=9.8, alignment=TA_CENTER, textColor=muted)
    table_header_style = ParagraphStyle("AICheckTableHeader", parent=base, fontSize=8.5, leading=10.8, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"))
    body_style = ParagraphStyle("AICheckBody", parent=base, fontSize=9.1, leading=13.2)
    reason_style = ParagraphStyle("AICheckReason", parent=base, fontSize=8.1, leading=11.4, textColor=colors.HexColor("#475569"))
    score_style = ParagraphStyle("AICheckScore", parent=base, fontSize=8.25, leading=10.8, alignment=TA_CENTER)
    note_style = ParagraphStyle("AICheckNote", parent=base, fontSize=8.3, leading=11.8, textColor=colors.HexColor("#475569"))

    def safe(value: Any) -> str:
        return html.escape(str(value or "")).replace("\n", "<br/>")

    def paragraph(value: Any, style: ParagraphStyle = base) -> Paragraph:
        return Paragraph(safe(value), style)

    def pill(text: str, bg: Any, fg: Any) -> Table:
        pill_style = ParagraphStyle(
            "AICheckPill",
            parent=base,
            fontSize=7.2,
            leading=9.2,
            alignment=TA_CENTER,
            textColor=fg,
        )
        table = Table([[Paragraph(safe(text), pill_style)]], hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), bg),
                    ("BOX", (0, 0), (-1, -1), 0.45, fg),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        return table

    def header_card() -> Table:
        meta_data = [
            [paragraph(f"生成时间：{detection_time}", meta_style), paragraph(f"来源文档：{title}", meta_style)],
            [paragraph(f"作者：{author}", meta_style), paragraph("分析类型：确定性本地规则", meta_style)],
            [paragraph(f"引擎：橘子中文写作自检 · 语言范围：{scope}", meta_style), ""],
        ]
        inner_width = content_width - 4 * mm - 16
        meta_table = Table(meta_data, colWidths=[inner_width * 0.38, inner_width * 0.62], hAlign="LEFT")
        meta_table.setStyle(
            TableStyle(
                [
                    ("SPAN", (0, 2), (1, 2)),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.45, border),
                    ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E7EDF5")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        content = [
            pill("文本特征诊断", blue_dark, colors.white),
            Spacer(1, 2.5 * mm),
            Paragraph("橘子中文写作自检报告", title_style),
            Paragraph("本机离线分析 · 颜色仅表示本地风格提示，不鉴定作者", subtitle_style),
            Spacer(1, 3 * mm),
            meta_table,
        ]
        table = Table([["", content]], colWidths=[4 * mm, content_width - 4 * mm], hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), blue_dark),
                    ("BACKGROUND", (1, 0), (1, 0), soft_slate),
                    ("BOX", (0, 0), (-1, -1), 0.55, border),
                    ("LEFTPADDING", (0, 0), (0, 0), 0),
                    ("RIGHTPADDING", (0, 0), (0, 0), 0),
                    ("LEFTPADDING", (1, 0), (1, 0), 8),
                    ("RIGHTPADDING", (1, 0), (1, 0), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (1, 0), (1, 0), 7),
                    ("BOTTOMPADDING", (1, 0), (1, 0), 7),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return table

    def section_title(text: str) -> Table:
        table = Table([["", paragraph(text, section_style)]], colWidths=[4 * mm, content_width - 4 * mm], hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), blue),
                    ("BACKGROUND", (1, 0), (1, 0), soft),
                    ("BOX", (0, 0), (-1, -1), 0.5, border),
                    ("LEFTPADDING", (0, 0), (0, 0), 0),
                    ("RIGHTPADDING", (0, 0), (0, 0), 0),
                    ("LEFTPADDING", (1, 0), (1, 0), 8),
                    ("RIGHTPADDING", (1, 0), (1, 0), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        return table

    def metric_table() -> Table:
        values = [
            (f"{summary['styleScore']*100:.1f}", "风格提示分 / 100", blue_dark, soft_blue),
            (percent(summary["flaggedRatio"]), "中高提示占比", amber, soft_amber),
            (percent(summary["remainingRatio"]), "低提示占比", green, soft_green),
            (str(summary["flaggedChars"]), "中高提示字符", red, soft_red),
            (str(summary["totalChars"]), "纳入正文字符", blue_dark, soft_blue),
        ]
        value_cells = []
        label_cells = []
        for value, label, color, tint in values:
            value_style = ParagraphStyle(f"AICheckMetricValue{label}", parent=metric_value_style, textColor=color)
            value_cells.append(Paragraph(safe(value), value_style))
            label_cells.append(Paragraph(safe(label), metric_label_style))
        table = Table([value_cells, label_cells], colWidths=[content_width / 5] * 5, hAlign="LEFT")
        table_style_commands: list[tuple[Any, ...]] = [
            ("BOX", (0, 0), (-1, -1), 0.55, border),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E6ECF4")),
            ("TOPPADDING", (0, 0), (-1, 0), 8),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
            ("TOPPADDING", (0, 1), (-1, 1), 0),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
        for index, (_, _, color, tint) in enumerate(values):
            table_style_commands.extend(
                [
                    ("BACKGROUND", (index, 0), (index, 1), tint),
                    ("LINEABOVE", (index, 0), (index, 0), 1.25, color),
                ]
            )
        table.setStyle(
            TableStyle(table_style_commands)
        )
        return table

    detection_time = str(scan.get("createdAt") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")).replace("T"," ",1)
    title = str(scan.get("documentTitle") or "untitled")
    author = str(scan.get("author") or "unknown")
    scope = scope_text
    scope += {"short":" · 短文本，结果容易波动", "insufficient_text":" · 正文不足，仅供逐段检查",
              "normal":""}[summary["languageInfo"]["lengthStatus"]]

    story: list[Any] = [
        header_card(),
        Spacer(1, 6 * mm),
        section_title("逐段诊断"),
        Spacer(1, 3 * mm),
        paragraph(summary["evidenceScope"]["label"] + ("：" + "；".join(summary["evidenceScope"]["reasons"]) if summary["evidenceScope"]["reasons"] else ""), note_style),
        metric_table(),
        Spacer(1, 3 * mm),
        paragraph("请自行阅读全文 · 核对事实 · 自主修改", section_style),
        paragraph(use_notice, note_style),
        paragraph(privacy_notice, note_style),
        paragraph(f"检测覆盖：{summary['coverage']['analyzedChars']:,}/{summary['coverage']['extractedChars']:,} 字符；"
                  f"未纳入 {summary['coverage']['excludedChars']:,}（表格 {summary['coverage']['excludedTableChars']:,}）。"
                  "未检测不等于低提示。页眉页脚、批注、脚注和图片文字不计；参考文献及其后默认排除。", note_style),
        Spacer(1, 6 * mm),
        section_title(f"片段分布图（{summary['fragmentCount']} 段）"),
        Spacer(1, 3 * mm),
        DistributionBars([row["result"].styleScore for row in rows]),
        Spacer(1, 2 * mm),
        Table(
            [[pill("低提示", soft_green, green), pill("中提示", soft_amber, amber), pill("高提示", soft_red, red)]],
            colWidths=[content_width / 3] * 3,
            hAlign="LEFT",
        ),
        Spacer(1, 2 * mm),
        paragraph(f"柱形越高表示本地提示分越高。中档从 {CONFIG['medium']*100:g} 分起，高档从 {CONFIG['high']*100:g} 分起；片段较多时按顺序合并，显示组内最高值。", note_style),
        paragraph("段号按非空段落编号，长段分片保留原位置；"+("本次含表格。" if scan.get("includeTables") else "默认不计表格。"), note_style),
        Spacer(1, 6 * mm),
        section_title(f"原文内容 / {score_label}（{summary['fragmentCount']} 段）"),
        Spacer(1, 3 * mm),
    ]

    table_data: list[list[Any]] = [[paragraph("原文内容", table_header_style), paragraph(score_label, table_header_style)]]
    for row in rows:
        result = row["result"]
        reason = report_reason(result)
        value = max(0.0, min(1.0, result.styleScore))
        label, accent, tint = risk_palette(value)
        original_cell = []
        c = row["chunk"]
        location = f'{section_name(c)} · 第 {c["paragraphId"]} 段 · 字符 {c["start"]+1}–{c["end"]}'
        original_cell.append(paragraph(location, reason_style))
        original_cell.append(paragraph(row["text"], body_style))
        if reason:
            original_cell.extend([Spacer(1, 2), paragraph(f"提示依据：{reason}", reason_style)])
        strategy = row.get("strategy")
        if strategy and strategy["decision"] != "retain":
            from lcw_strategy import compact_advice
            original_cell.extend([Spacer(1, 2), paragraph("润色建议：" + compact_advice(strategy), reason_style)])
        display = f"{value*100:.1f} / 100"
        score = Paragraph(
            f'<b>{label}</b><br/><font color="{accent.hexval()}">{display}</font>',
            score_style,
        )
        table_data.append([original_cell, score])

    report_table = LongTable(table_data, colWidths=[content_width * 0.74, content_width * 0.26], repeatRows=1, hAlign="LEFT", splitByRow=1, splitInRow=1)
    table_style_commands: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), soft_blue),
        ("BOX", (0, 0), (-1, -1), 0.45, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5EAF1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for row_index in range(1, len(table_data)):
        result = rows[row_index - 1]["result"]
        value = max(0.0, min(1.0, result.styleScore))
        _, accent, tint = risk_palette(value)
        table_style_commands.extend(
            [
                ("BACKGROUND", (0, row_index), (-1, row_index), tint),
                ("LINEBEFORE", (1, row_index), (1, row_index), 1.0, accent),
            ]
        )
    report_table.setStyle(TableStyle(table_style_commands))
    story.append(report_table)
    def draw_page(canvas_obj: Any, doc_obj: Any) -> None:
        canvas_obj.saveState()
        header_h = 8.5 * mm
        canvas_obj.setFillColor(soft_slate)
        canvas_obj.rect(0, page_h - header_h, page_w, header_h, stroke=0, fill=1)
        canvas_obj.setStrokeColor(blue_dark)
        canvas_obj.setLineWidth(0.7)
        canvas_obj.line(0, page_h - header_h, page_w, page_h - header_h)
        canvas_obj.setFont(font_name, 7.6)
        canvas_obj.setFillColor(blue_dark)
        canvas_obj.drawString(doc_obj.leftMargin, page_h - 5.6 * mm, "橘子中文写作自检")
        canvas_obj.setFillColor(muted)
        canvas_obj.drawRightString(page_w - doc_obj.rightMargin, page_h - 5.6 * mm, f"第 {doc_obj.page} 页")
        footer_y = 10 * mm
        canvas_obj.setStrokeColor(colors.HexColor("#E5E7EB"))
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(doc_obj.leftMargin, footer_y + 4, page_w - doc_obj.rightMargin, footer_y + 4)
        canvas_obj.setFont(font_name, 7.5)
        canvas_obj.setFillColor(muted)
        canvas_obj.drawString(doc_obj.leftMargin, footer_y - 1, "橘子中文写作自检 · 风格提示分不是 AI 生成概率")
        canvas_obj.drawRightString(page_w - doc_obj.rightMargin, footer_y - 1, f"第 {doc_obj.page} 页")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
