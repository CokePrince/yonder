"""Render the same topic analysis and evidence figures in all download formats."""
import base64
import io
import os
from collections import Counter
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .topic_report_charts import render_annotated_image_plate, render_topic_chart


FONT_PATHS = (
    Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/simhei.ttf",
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)
COMPONENT_LABELS = {
    "C02": "经历记录", "C03": "话题选择", "C04": "图片标注", "C05": "选项选择",
    "C06": "语义核对", "C07a": "部位圈画", "C07b": "方向标注", "C07m": "机型确认",
    "C08": "排序", "C09": "观点对比", "C10": "归类", "C11": "媒体选段", "C12": "总览确认",
}


def _bytes(image, format="PNG", **options):
    buf = io.BytesIO()
    image.save(buf, format, **options)
    return buf.getvalue()


def _image_figure(source, region):
    img_input = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    with Image.open(img_input) as img_file:
        image = ImageOps.exif_transpose(img_file).convert("RGB")
        image.thumbnail((1280, 1000))
        if region:
            x, y = region["x"] * image.width, region["y"] * image.height
            draw = ImageDraw.Draw(image)
            width = max(2, image.width // 160)
            if region["shape"] == "point":
                radius = 3 * width
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="#0f946a", width=width)
            else:
                right = x + region["width"] * image.width
                bottom = y + region["height"] * image.height
                draw.rectangle((x, y, right, bottom), outline="#0f946a", width=width)
        return _bytes(image, "JPEG", quality=88, optimize=True)


def _coverage_chart(records, total):
    by_session = {(item["id"].split("-")[0], item["component"]) for item in records if "component" in item}
    counts = Counter(component for _, component in by_session)
    if counts:
        data = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        caption = "各组件收到有效提交的访谈场数。同一场访谈的重复提交只计一次。"
        labels = [(component, f"{component} {COMPONENT_LABELS.get(component, '')}", count) for component, count in data]
    else:
        speaking = {item["id"].split("-")[0] for item in records if item.get("speaker") == "participant"}
        labels = [("Interviews", "纳入访谈", total), ("With responses", "含受访者发言", len(speaking))]
        caption = "样本覆盖情况。各项数值以本报告所纳入的访谈为分母。"
    font_path = next((path for path in FONT_PATHS if path.is_file()), None)
    font = ImageFont.truetype(str(font_path), 25) if font_path else ImageFont.load_default(size=23)
    image = Image.new("RGB", (880, 40 + 48 * len(labels)), "#f2f7f5")
    draw = ImageDraw.Draw(image)
    for i, (code, label, count) in enumerate(labels):
        y = 20 + i * 48
        draw.text((24, y + 14), label if font_path else code, font=font, fill="#1c3831", anchor="lm")
        draw.rounded_rectangle((230, y + 4, 737, y + 26), radius=8, fill="#dbe8e3")
        if count:
            draw.rounded_rectangle((230, y + 4, 230 + int(507 * count / total), y + 26), radius=8, fill="#278272")
        draw.text((763, y + 14), f"{count}/{total}", font=font, fill="#1c3831", anchor="lm")
    alt = "，".join(f"{label} {count}/{total} 场" for _, label, count in labels)
    return {"caption": caption, "alt": alt, "mime": "image/png", "data": _bytes(image)}, {
        "type": "bar_chart", "schema_version": 1, "figure_index": 0,
        "data": {"total": total, "values": [{"key": code, "label": label, "count": count}
                                          for code, label, count in labels]},
    }


def _md(text):
    # Model text and topic titles are data. Keep Markdown syntax in the report's own layout.
    return " ".join(text.split()).translate(str.maketrans({c: "\\" + c for c in "\\`*_{}[]<>|~#"}))


def _markdown(title, subtitle, blocks, figures, source_lines, *, tables=None):
    tables = tables or []
    lines = [f"# {_md(title)}", "", _md(subtitle)]
    placed_figs = set()
    placed_tbls = set()

    def emit_table(tbl):
        headers = [str(h) for h in (tbl.get("headers") or [])]
        rows = tbl.get("rows") or []
        if not headers:
            return
        if tbl.get("title"):
            lines.extend(["", f"### {_md(str(tbl['title']))}"])
        lines.extend(["", "| " + " | ".join(_md(h) for h in headers) + " |",
                      "| " + " | ".join("---" for _ in headers) + " |"])
        for r in rows:
            cells = [_md(str(c)) for c in (list(r) + [""] * len(headers))[:len(headers)]]
            lines.append("| " + " | ".join(cells) + " |")

    def emit_fig(fig):
        diagram = base64.b64encode(fig["data"]).decode("ascii")
        lines.extend(["", f"![{_md(fig['alt'])}](data:{fig['mime']};base64,{diagram})", "", _md(fig["caption"]), ""])

    sec_idx = -1
    for heading, paragraphs in blocks:
        is_sec = heading not in ("执行摘要", "分析范围", "行动优先级建议", "局限与核验")
        if is_sec:
            sec_idx += 1
        lines.extend(["", f"## {_md(heading)}", "", *[f"- {_md(p)}" for p in paragraphs]])
        if is_sec:
            for ti, tbl in enumerate(tables):
                if tbl.get("section_index") == sec_idx:
                    emit_table(tbl)
                    placed_tbls.add(ti)
            for fi, fig in enumerate(figures):
                if fig.get("section_index") == sec_idx:
                    emit_fig(fig)
                    placed_figs.add(fi)
    for ti, tbl in enumerate(tables):
        if ti not in placed_tbls:
            emit_table(tbl)
    remaining_figs = [(fi, fig) for fi, fig in enumerate(figures) if fi not in placed_figs]
    if remaining_figs:
        lines.extend(["", "## 图表与原始标注", ""])
        for _, fig in remaining_figs:
            emit_fig(fig)
    lines.extend(["", "## 来源索引", "", *[f"- {_md(line)}" for line in source_lines], ""])
    return "\n".join(lines).encode("utf-8")


def _word(title, subtitle, blocks, figures, source_lines, *, executive_summary="", recommendations=None, tables=None):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    tables = tables or []
    doc = Document()
    for name in ("Normal", "Title", "Heading 1", "Caption", "List Bullet"):
        style = doc.styles[name]
        style.font.name = "Microsoft YaHei"
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.styles["Heading 1"].font.color.rgb = RGBColor(0x1E, 0x59, 0x4A)
    doc.core_properties.title = title
    doc.add_heading(title, 0)
    sub_p = doc.add_paragraph(subtitle)
    sub_p.runs[0].font.color.rgb = RGBColor(0x52, 0x65, 0x62)

    def shade_cell(cell, hex_color):
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), hex_color)
        cell._tc.get_or_add_tcPr().append(shd)

    def emit_table(tbl):
        headers = [str(h) for h in (tbl.get("headers") or [])]
        rows = tbl.get("rows") or []
        if not headers:
            return
        if tbl.get("title"):
            p = doc.add_paragraph()
            run = p.add_run(str(tbl["title"]))
            run.bold = True
            run.font.color.rgb = RGBColor(0x1E, 0x59, 0x4A)
        wtbl = doc.add_table(rows=1, cols=len(headers))
        wtbl.style = "Table Grid"
        for i, h in enumerate(headers):
            c = wtbl.rows[0].cells[i]
            shade_cell(c, "1E594A")
            p = c.paragraphs[0]
            r = p.add_run(h)
            r.bold = True
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            r.font.size = Pt(9.5)
        for r_idx, rdata in enumerate(rows):
            row = wtbl.add_row().cells
            for i in range(len(headers)):
                val = str(rdata[i]) if i < len(rdata) else ""
                if r_idx % 2 == 1:
                    shade_cell(row[i], "F5F9F7")
                p = row[i].paragraphs[0]
                run = p.add_run(val)
                run.font.size = Pt(9.5)

    def emit_fig(figure):
        image = io.BytesIO(figure["data"])
        with Image.open(image) as dimensions:
            width, height = dimensions.size
        image.seek(0)
        shape = doc.add_picture(image, width=Cm(min(15.2, 11.5 * width / max(height, 1))))
        shape._inline.docPr.set("descr", figure["alt"])
        paragraph = doc.paragraphs[-1]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next = True
        doc.add_paragraph(figure["caption"], style="Caption")

    if executive_summary:
        doc.add_heading("执行摘要", 1)
        tbl = doc.add_table(rows=1, cols=1)
        cell = tbl.cell(0, 0)
        shade_cell(cell, "F5F9F7")
        cell.text = "\n".join(executive_summary) if isinstance(executive_summary, list) else str(executive_summary)

    placed_figs = set()
    placed_tbls = set()
    sec_idx = -1
    for heading, paragraphs in blocks:
        if heading in ("执行摘要", "行动优先级建议") and (executive_summary or recommendations):
            continue
        is_sec = heading not in ("执行摘要", "分析范围", "行动优先级建议", "局限与核验")
        if is_sec:
            sec_idx += 1
        doc.add_heading(heading, 1)
        for paragraph in paragraphs:
            doc.add_paragraph(paragraph, style="List Bullet")
        if is_sec:
            for ti, tbl in enumerate(tables):
                if tbl.get("section_index") == sec_idx:
                    emit_table(tbl)
                    placed_tbls.add(ti)
            for fi, fig in enumerate(figures):
                if fig.get("section_index") == sec_idx:
                    emit_fig(fig)
                    placed_figs.add(fi)

    for ti, tbl in enumerate(tables):
        if ti not in placed_tbls:
            emit_table(tbl)

    if recommendations:
        doc.add_heading("行动优先级建议", 1)
        rtbl = doc.add_table(rows=1, cols=3)
        rtbl.style = "Table Grid"
        for i, h in enumerate(("优先级", "改进方向", "依据与说明")):
            c = rtbl.rows[0].cells[i]
            shade_cell(c, "1E594A")
            r = c.paragraphs[0].add_run(h)
            r.bold = True
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        for rec in recommendations:
            row = rtbl.add_row().cells
            row[0].text = str(rec.get("priority") or "P1")
            row[1].text = str(rec.get("title") or "")
            detail = str(rec.get("action") or rec.get("detail") or "")
            ev = ", ".join(rec.get("sources") or []) or str(rec.get("evidence") or "")
            row[2].text = f"{detail}（{ev}）" if ev else detail

    remaining_figs = [fig for fi, fig in enumerate(figures) if fi not in placed_figs]
    if remaining_figs:
        doc.add_heading("图表与原始标注", 1)
        for figure in remaining_figs:
            emit_fig(figure)
    doc.add_heading("来源索引", 1)
    for line in source_lines:
        doc.add_paragraph(line)
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def _pdf(title, subtitle, blocks, figures, source_lines, *, tables=None):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image as PdfImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    tables = tables or []
    font_path = next((path for path in FONT_PATHS if path.is_file()), None)
    font_name = "InterviewReportCJK" if font_path else "STSong-Light"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)) if font_path else UnicodeCIDFont(font_name))
    body = ParagraphStyle("body", fontName=font_name, fontSize=11, leading=17, spaceAfter=8, wordWrap="CJK")
    heading = ParagraphStyle("heading", parent=body, fontSize=16, leading=23, spaceBefore=14,
                             textColor=colors.HexColor("#1d6559"), keepWithNext=True)
    cover = ParagraphStyle("title", parent=heading, fontSize=23, leading=32, spaceBefore=0)
    caption = ParagraphStyle("caption", parent=body, fontSize=10, alignment=TA_CENTER)
    tbl_cell = ParagraphStyle("tbl_cell", parent=body, fontSize=9.5, leading=13, spaceAfter=0)
    tbl_head = ParagraphStyle("tbl_head", parent=tbl_cell, textColor=colors.white)

    def paragraph(text, style=body):
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    def emit_table(tbl):
        headers = [str(h) for h in (tbl.get("headers") or [])]
        rows = tbl.get("rows") or []
        if not headers:
            return
        if tbl.get("title"):
            story.append(paragraph(str(tbl["title"]), heading))
        data = [[paragraph(h, tbl_head) for h in headers]]
        for r in rows:
            data.append([paragraph(str(r[i]) if i < len(r) else "", tbl_cell) for i in range(len(headers))])
        col_w = 499 / len(headers)
        t = Table(data, colWidths=[col_w] * len(headers), repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e594a")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f9f7")]),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dce7e2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.extend([t, Spacer(1, 8)])

    def emit_fig(figure):
        image = PdfImage(io.BytesIO(figure["data"]))
        scale = min(485 / image.imageWidth, 310 / image.imageHeight)
        image.drawWidth, image.drawHeight = image.imageWidth * scale, image.imageHeight * scale
        story.append(KeepTogether([image, Spacer(1, 6), paragraph(figure["caption"], caption)]))

    topic, _, report_title = title.rpartition("｜")
    story = [paragraph(report_title or title, cover)]
    if report_title:
        story.append(paragraph(topic, heading))
    story.append(paragraph(subtitle))

    placed_figs, placed_tbls = set(), set()
    sec_idx = -1
    for name, paragraphs in blocks:
        is_sec = name not in ("执行摘要", "分析范围", "行动优先级建议", "局限与核验")
        if is_sec:
            sec_idx += 1
        story.extend([paragraph(name, heading), *[paragraph("- " + p) for p in paragraphs]])
        if is_sec:
            for ti, tbl in enumerate(tables):
                if tbl.get("section_index") == sec_idx:
                    emit_table(tbl)
                    placed_tbls.add(ti)
            for fi, fig in enumerate(figures):
                if fig.get("section_index") == sec_idx:
                    emit_fig(fig)
                    placed_figs.add(fi)

    for ti, tbl in enumerate(tables):
        if ti not in placed_tbls:
            emit_table(tbl)

    remaining_figs = [fig for fi, fig in enumerate(figures) if fi not in placed_figs]
    if remaining_figs:
        story.append(paragraph("图表与原始标注", heading))
        for figure in remaining_figs:
            emit_fig(figure)
    story.append(paragraph("来源索引", heading))
    story.extend(paragraph(line) for line in source_lines)
    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, title=title, leftMargin=48, rightMargin=48,
                      topMargin=45, bottomMargin=45).build(story)
    return output.getvalue()


def build_report(topic, all_records, model, created_at, sample, records, sources, excluded, analysis, images):
    custom_title = str(getattr(analysis, "report_title", "") or "").strip()
    title = custom_title or f"{topic}｜访谈分析报告"
    scope = "全部可分析记录" if all_records else "指定记录"
    subtitle = f"{scope} · {len(sample)} 场访谈 · {model} · {created_at[:10]}"
    description = [
        f"本报告纳入 {len(sample)} 场访谈，使用对话及已提交的组件结果。每场访谈取生成时的记录快照。",
        *[f"{reason}，未纳入 {count} 场。" for reason, count in excluded.items()],
    ]
    coverage, chart = _coverage_chart(records, len(sample))
    raw_charts = getattr(analysis, "charts", None) or []
    if isinstance(raw_charts, dict):
        pain_points = raw_charts.get("pain_points") or []
        chart_specs = [{
            "type": "horizontal_bar",
            "title": "核心痛点与需求分布",
            "unit": "场",
            "items": [
                {"label": p.get("label", ""), "value": p.get("count", 0), "badge": p.get("tag", "")}
                for p in pain_points if isinstance(p, dict) and p.get("label")
            ],
        }] if pain_points else []
    else:
        chart_specs = list(raw_charts)
    figures = []
    for spec in chart_specs[:3]:
        if isinstance(spec, dict):
            rendered_chart = render_topic_chart(spec)
            if rendered_chart:
                figures.append(rendered_chart)
    if not figures:
        figures = [coverage]

    callout_map = {
        str(c.get("ref")): (
            str(c.get("text") or c.get("callout") or ""),
            c.get("section_index") if isinstance(c.get("section_index"), int) else None,
        )
        for c in (getattr(analysis, "image_callouts", None) or [])
        if isinstance(c, dict) and c.get("ref")
    }
    ranked_images = dict.fromkeys([*analysis.figures, *images])
    max_figures = 7 if chart_specs else 5
    for ref in ranked_images:
        if ref not in images:
            continue
        path, region = images[ref]
        label = COMPONENT_LABELS.get(sources[ref]["kind"], "图片标注")
        callout, sec_idx = callout_map.get(ref, ("", None))
        caption = f"{ref} · {label} · {callout}" if callout else f"{ref} · {label} · 受访者提交的标注图"
        try:
            if callout:
                data = render_annotated_image_plate(path, region, callout, caption)
                mime = "image/png"
            else:
                data = _image_figure(path, region)
                mime = "image/jpeg"
        except OSError:
            continue
        fig_entry = {"caption": caption, "alt": caption, "mime": mime, "data": data, "source": ref}
        if sec_idx is not None:
            fig_entry["section_index"] = sec_idx
        figures.append(fig_entry)
        if len(figures) >= max_figures:
            break
    sections = [section.model_dump() for section in analysis.sections]
    raw_summary = getattr(analysis, "executive_summary", "")
    exec_lines = ([s.strip() for s in raw_summary if isinstance(s, str) and s.strip()]
                  if isinstance(raw_summary, list)
                  else ([raw_summary.strip()] if isinstance(raw_summary, str) and raw_summary.strip() else []))
    exec_summary = "\n".join(exec_lines)
    recommendations = getattr(analysis, "recommendations", None) or []
    blocks = [("分析范围", description)]
    if exec_lines:
        blocks.insert(0, ("执行摘要", exec_lines))
    for section in sections:
        blocks.append((section["title"], [
            f'{finding["text"]} [{", ".join(finding["sources"])}]' for finding in section["findings"]
        ]))
    if recommendations:
        blocks.append(("行动优先级建议", [
            f'[{rec.get("priority", "P1")}] {rec.get("title", "")}：{rec.get("action") or rec.get("detail", "")}'
            + (f'（{", ".join(rec.get("sources") or []) or rec.get("evidence")}）'
               if (rec.get("sources") or rec.get("evidence")) else "")
            for rec in recommendations
        ]))
    limitations = [*analysis.limitations, "该报告基于访谈样本与模型归纳，关键引文与解释需结合来源核验。"]
    blocks.append(("局限与核验", limitations))
    cited = {ref for section in analysis.sections for finding in section.findings for ref in finding.sources}
    cited.update(ref for rec in recommendations for ref in (rec.get("sources") or []) if ref in sources)
    cited.update(figure["source"] for figure in figures if "source" in figure)
    references = {ref: source for ref, source in sources.items() if ref in cited}
    source_lines = [f'{item["label"]} · 会话 {item["session_id"]} · 截至事件 #{item["through_sequence"]}'
                    for item in sample]
    source_lines.extend(f'{ref} · {COMPONENT_LABELS.get(source["kind"], source["kind"])} · 事件 {source["event_id"]}'
                        for ref, source in references.items())
    tables = [t for t in (getattr(analysis, "tables", None) or []) if isinstance(t, dict) and t.get("headers")]
    args = (title, subtitle, blocks, figures, source_lines)
    downloads = {
        "md": _markdown(*args, tables=tables),
        "pdf": _pdf(*args, tables=tables),
        "docx": _word(*args, executive_summary=exec_summary, recommendations=recommendations, tables=tables),
    }
    return {
        "title": title, "subtitle": subtitle, "description": description,
        "executive_summary": exec_summary, "recommendations": recommendations, "tables": tables,
        "sections": sections, "limitations": limitations, "sample": sample,
        "references": references, "structured_data": [chart],
    }, figures, downloads
