"""将竞品调研 Markdown 与指标配置转换成 Excel、Word 和 PNG。"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from xml.etree import ElementTree

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties
from openpyxl.writer.theme import theme_xml
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin


HERE = Path(__file__).resolve().parent
BOOK_NAME = "人形机器人竞品对比.xlsx"
DOC_NAME = "人形机器人竞品调研报告.docx"
FONT_NAME = "Microsoft YaHei"
INK = "233B50"
TEXT = "263544"
MUTED = "526879"
BLUE = "336B87"
PALE = "EEF4F7"
RULE = "D9E3E8"
WHITE = "FFFFFF"
SOURCE_DEF = re.compile(r"^\[([A-Za-z0-9_-]+)\]:\s+(https?://\S+)\s*$")
SECTION = re.compile(r"^##\s+(\d+)\.\s+(.+)$")
REF_LINK = re.compile(r"\[([^\]\n]+)\]\[([A-Za-z0-9_-]+)\]")
INLINE = re.compile(
    r"\[([^\]\n]+)\]\[([A-Za-z0-9_-]+)\]"
    r"|\[([^\]\n]+)\]\((https?://[^)\s]+)\)"
    r"|\*\*([^*\n]+)\*\*|`([^`\n]+)`"
)
LIST_ITEM = re.compile(r"^(-|\d+\.)\s+(.+)$")
TABLE_SEPARATOR = re.compile(r":?-{3,}:?")


@dataclass
class Section:
    title: str
    lines: list[str]


@dataclass
class Report:
    title: str
    opening: list[str]
    sections: dict[int, Section]
    sources: dict[str, str]
    source_labels: dict[str, str]

    @property
    def dateline(self) -> str:
        return text_only(self.opening[0]) if self.opening else "资料日期见正文"


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]


@dataclass
class Metric:
    id: str
    company: str
    name: str
    period: str
    unit: str
    status: str
    scope: str
    source: str
    value: Decimal | None


@dataclass
class Chart:
    file: str
    title: str
    subtitle: str
    items: list[tuple[str, Metric]]
    source_label: str
    note: str

    @property
    def basis(self) -> Metric:
        return self.items[0][1]


def read_report(path: Path) -> Report:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    content: list[str] = []
    sources: dict[str, str] = {}
    for line in lines:
        definition = SOURCE_DEF.fullmatch(line)
        if not definition:
            content.append(line)
            continue
        reference, url = definition.groups()
        if reference in sources or not urlsplit(url).hostname:
            raise ValueError(f"重复或无效的来源定义 {reference}")
        sources[reference] = url

    labels: dict[str, str] = {}
    for label, reference in REF_LINK.findall("\n".join(content)):
        if reference not in sources:
            raise ValueError(f"来源 {reference} 在正文中被引用，但缺少 URL 定义")
        labels.setdefault(reference, label)

    title = ""
    opening: list[str] = []
    sections: dict[int, Section] = {}
    current = opening
    for line in content:
        if not title and line.startswith("# "):
            title = line[2:].strip()
            continue
        match = SECTION.fullmatch(line)
        if match:
            number, heading = match.groups()
            index = int(number)
            if index in sections:
                raise ValueError(f"重复的报告章节 {index}")
            sections[index] = Section(f"{number}. {heading}", [])
            current = sections[index].lines
        elif title:
            current.append(line)
    if not title or list(sections) != list(range(1, 10)) or not sources:
        raise ValueError("输入需包含一级标题、有序的 1 至 9 节及可追溯的来源定义")
    return Report(title, [line for line in opening if line.strip()], sections, sources, labels)


def text_only(text: str, source_ids: bool = False) -> str:
    def replace(match: re.Match) -> str:
        label, ref, direct, _, bold, code = match.groups()
        if ref:
            return f"[{ref}]" if source_ids else label
        return direct or bold or code or ""

    value = INLINE.sub(replace, text)
    return re.sub(r"(\[[A-Za-z0-9_-]+\])\s*·\s*(?=\[)", r"\1 ", value)


def table_fields(line: str) -> list[str]:
    return [part.replace(r"\|", "|").strip() for part in re.split(r"(?<!\\)\|", line.strip()[1:-1])]


def blocks(lines: list[str]):
    """Yield native tables, list items, or paragraphs from the report's Markdown."""
    pending: list[str] = []
    row = 0
    while row < len(lines):
        line = lines[row].strip()
        if line.startswith("|") and line.endswith("|"):
            if pending:
                yield "paragraph", " ".join(pending)
                pending.clear()
            rows = []
            while row < len(lines):
                table_line = lines[row].strip()
                if not (table_line.startswith("|") and table_line.endswith("|")):
                    break
                rows.append(table_fields(table_line))
                row += 1
            width = len(rows[0])
            if (
                len(rows) < 3
                or any(len(fields) != width for fields in rows)
                or not all(TABLE_SEPARATOR.fullmatch(field) for field in rows[1])
            ):
                raise ValueError(f"Markdown 表格格式不完整：{' / '.join(rows[0])}")
            yield "table", Table(rows[0], rows[2:])
            continue
        match = LIST_ITEM.fullmatch(line)
        if not line or match:
            if pending:
                yield "paragraph", " ".join(pending)
                pending.clear()
            if match:
                yield ("bullet" if match[1] == "-" else "number"), match[2]
        else:
            pending.append(line)
        row += 1
    if pending:
        yield "paragraph", " ".join(pending)


def extract_metrics(report: Report, path: Path) -> tuple[list[Metric], list[Chart]]:
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    metrics: dict[str, Metric] = {}
    for spec in config["metrics"]:
        reference = spec["source"]
        if reference not in report.sources or spec["id"] in metrics:
            raise ValueError(f"重复的指标或未定义的来源：{spec['id']} / {reference}")
        value = None
        if spec.get("pattern"):
            references = [
                ref
                for line in report.sections[spec["section"]].lines
                if f"][{reference}]" in line
                for ref in re.finditer(spec["pattern"], line)
            ]
            if len(references) != 1:
                raise ValueError(
                    f"指标 {spec['id']} 在第 {spec['section']} 节 [{reference}] "
                    f"匹配 {len(references)} 次，应为 1。请检查报告表述与指标配置。"
                )
            value = Decimal(references[0]["value"].replace(",", ""))
            if not value.is_finite() or (spec["unit"] == "%" and not 0 <= value <= 100):
                raise ValueError(f"指标值超出允许范围：{spec['id']}")
        if (value is None) != (spec["status"] == "待验证"):
            raise ValueError(f"指标 {spec['id']} 的数值与证据状态冲突")
        metrics[spec["id"]] = Metric(
            spec["id"], spec["company"], spec["name"], spec["period"], spec["unit"],
            spec["status"], spec["scope"], reference, value,
        )

    charts: list[Chart] = []
    names = {BOOK_NAME, DOC_NAME}
    for spec in config["charts"]:
        filename = spec["file"]
        if filename in names or not re.fullmatch(r"[^\\/:*?\"<>|]+\.png", filename, re.IGNORECASE):
            raise ValueError(f"图表文件名不合法或重复：{filename}")
        names.add(filename)
        items = [(entry["label"], metrics[entry["metric"]]) for entry in spec["series"]]
        equivalents = {
            (metric.period, metric.unit, metric.status, metric.scope, metric.source)
            for _, metric in items
        }
        if len({metric.id for _, metric in items}) != len(items) or len(items) < 2 or len(equivalents) != 1 or any(
            metric.value is None or metric.value < 0 for _, metric in items
        ):
            raise ValueError(f"图表 {filename} 需要至少两项来自同来源、同范围、同期间的可比非负数值")
        basis = items[0][1]
        for missing_id in spec.get("missing", []):
            missing = metrics[missing_id]
            if missing.value is not None or (missing.period, missing.unit, missing.source) != (
                basis.period, basis.unit, basis.source
            ):
                raise ValueError(f"图表 {filename} 的待验证项与图表口径不一致：{missing_id}")
        charts.append(Chart(filename, spec["title"], spec["subtitle"], items, spec["source_label"], spec["note"]))
    return list(metrics.values()), charts


def choose_font(requested: Path | None) -> Path:
    if requested is not None:
        if requested.is_file():
            return requested
        raise ValueError(f"指定的字体文件不存在：{requested}")
    windows_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [
        windows_fonts / "msyh.ttc",
        windows_fonts / "NotoSansSC-VF.ttf",
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ValueError("未找到可用的中文字体。用 --font 指向本机的中文 TTF、TTC 或 OTF。")


def numeric_label(value: Decimal, unit: str) -> str:
    return f"{value:,.{max(0, -value.as_tuple().exponent)}f}{unit}"


def tick_size(max_value: float) -> float:
    if not max_value:
        return 1.0
    base = 10 ** math.floor(math.log10(max_value / 4))
    return next(base * step for step in (1, 2, 2.5, 5, 10) if base * step >= max_value / 4)


def render_chart(chart: Chart, path: Path, report: Report, font_path: Path) -> None:
    width = 1500
    height = 500 + max(0, len(chart.items) - 2) * 76
    regular = lambda size: ImageFont.truetype(str(font_path), size)
    bold_path = font_path.with_name("msyhbd.ttc") if font_path.name == "msyh.ttc" else font_path
    bold = lambda size: ImageFont.truetype(str(bold_path if bold_path.is_file() else font_path), size)
    image = Image.new("RGB", (width, height), f"#{WHITE}")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((3, 3, width - 4, height - 4), radius=27, outline=f"#{RULE}", width=3)
    draw.rounded_rectangle((46, 37, 55, 132), radius=4, fill=f"#{BLUE}")
    draw.text((78, 38), chart.title, font=bold(50), fill=f"#{INK}")
    draw.text((81, 104), chart.subtitle, font=regular(29), fill=f"#{MUTED}")

    step = tick_size(max(float(metric.value) for _, metric in chart.items))
    count = max(1, math.ceil(max(float(metric.value) for _, metric in chart.items) / step))
    max_axis = step * count
    left, right = 345, 1210
    top = 178
    axis_y = top + len(chart.items) * 76
    axis_unit = chart.basis.unit
    for index in range(count + 1):
        x = left + (right - left) * index / count
        draw.line((x, top, x, axis_y), fill=f"#{RULE}", width=2)
        tick = format(index * step, ",g")
        draw.text((x, axis_y + 14), tick, font=regular(24), fill=f"#{MUTED}", anchor="mt")
    draw.text((right + 84, axis_y + 14), axis_unit, font=regular(24), fill=f"#{MUTED}")
    for index, (label, metric) in enumerate(chart.items):
        y = top + index * 76 + 34
        endpoint = left + (right - left) * float(metric.value) / max_axis
        color = (INK, BLUE, "487A74", "69769D")[index % 4]
        draw.text((300, y), label, font=bold(33), fill=f"#{INK}", anchor="rm")
        if endpoint > left:
            draw.rounded_rectangle((left, y - 22, endpoint, y + 22), radius=8, fill=f"#{color}")
        draw.text((endpoint + 20, y), numeric_label(metric.value, metric.unit),
                  font=bold(33), fill=f"#{INK}", anchor="lm")
    draw.line((70, height - 120, width - 70, height - 120), fill=f"#{RULE}", width=2)
    draw.text((74, height - 99), chart.source_label, font=bold(26), fill=f"#{BLUE}")
    draw.text((74, height - 57), chart.note, font=regular(26), fill=f"#{MUTED}")

    metadata = PngImagePlugin.PngInfo()
    metadata.add_itxt("Source", report.sources[chart.basis.source])
    metadata.add_itxt("Data", json.dumps(
        {label: {"value": str(metric.value), "unit": metric.unit, "period": metric.period}
         for label, metric in chart.items},
        ensure_ascii=False,
    ))
    metadata.add_itxt("Description", chart.subtitle + "。" + chart.note)
    image.save(path, pnginfo=metadata, dpi=(220, 220))


def sheet_base(workbook: Workbook, name: str, title: str, widths: list[int], dateline: str):
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 90
    sheet.column_dimensions["A"].width = 2
    for index, width in enumerate(widths, 2):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet["B2"] = title
    sheet["B2"].font = Font(name=FONT_NAME, size=14, bold=True, color=INK)
    sheet.row_dimensions[2].height = 25
    for index in range(2, len(widths) + 2):
        cell = sheet.cell(2, index)
        cell.border = Border(bottom=Side(style="thin", color=RULE))
        cell.alignment = Alignment(vertical="center")
    sheet["B3"] = name
    sheet["B3"].font = Font(name=FONT_NAME, size=10, color=MUTED)
    sheet["B5"] = dateline
    sheet["B5"].font = Font(name=FONT_NAME, size=10, italic=True, color=MUTED)
    sheet.row_dimensions[5].height = 17
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    for margin in ("left", "right", "top", "bottom"):
        setattr(sheet.page_margins, margin, 0.25)
    return sheet


def section_band(sheet, row: int, title: str, width: int) -> None:
    sheet.cell(row, 1, "x").font = Font(name=FONT_NAME, size=9, color="B4C4CE")
    for column in range(2, width + 2):
        cell = sheet.cell(row, column)
        cell.fill = PatternFill("solid", fgColor=PALE)
        cell.alignment = Alignment(vertical="center")
    sheet.cell(row, 2, title).font = Font(name=FONT_NAME, size=10, bold=True, color=INK)
    sheet.row_dimensions[row].height = 21
    sheet.row_dimensions[row + 1].height = 6


def write_cell(cell, value, *, bold=False, header=False, alternate=False, link=None):
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"
    color = BLUE if link else INK if header or bold else TEXT
    cell.font = Font(name=FONT_NAME, size=10, bold=bold or header, color=color,
                     underline="single" if link else None)
    cell.alignment = Alignment(
        vertical="center", horizontal="center" if header else "right" if isinstance(value, (float, int)) else "left",
        wrap_text=True,
    )
    if header:
        cell.fill = PatternFill("solid", fgColor="F2F2F2")
        cell.border = Border(bottom=Side(style="thin", color=RULE))
    elif alternate:
        cell.fill = PatternFill("solid", fgColor="F7FAFB")
    if link:
        cell.hyperlink = link


def row_height(values, widths: list[int], font) -> int:
    lines = 1
    for value, width in zip(values, widths):
        if not isinstance(value, str):
            continue
        # Fit against the saved width with a small reserve for Excel cell padding.
        pixels = max(32, width * 7 - 13)
        estimated = sum(max(1, math.ceil(font.getlength(part) / pixels)) for part in value.split("\n"))
        lines = max(lines, estimated)
    return 14 if lines == 1 else min(409, lines * 15 + 6)


def finish_sheet(sheet, last_row: int, width: int) -> None:
    sheet.print_area = f"B2:{get_column_letter(width + 1)}{last_row}"


def add_excel_table(sheet, first_row: int, title: str, table: Table, widths: list[int], font) -> int:
    section_band(sheet, first_row, title, len(widths))
    header = [text_only(item) for item in table.headers]
    row = first_row + 2
    for col, value in enumerate(header, 2):
        write_cell(sheet.cell(row, col), value, header=True)
    sheet.row_dimensions[row].height = max(19, row_height(header, widths, font))
    for offset, fields in enumerate(table.rows, 1):
        values = [text_only(item, source_ids=True) for item in fields]
        for col, value in enumerate(values, 2):
            write_cell(sheet.cell(row + offset, col), value, bold=col == 2, alternate=offset % 2 == 0)
        sheet.row_dimensions[row + offset].height = row_height(values, widths, font)
    return row + len(table.rows)


def write_excel(report: Report, metrics: list[Metric], destination: Path, font_path: Path) -> None:
    book = Workbook()
    book.remove(book.active)
    book.calculation = CalcProperties(calcMode="autoNoTable", iterate=True, iterateCount=100, iterateDelta=0.001)
    book._named_styles["Normal"].font = Font(name=FONT_NAME, size=10, color=TEXT)
    book._named_styles["Normal"].alignment = Alignment(vertical="center")
    theme = ElementTree.fromstring(theme_xml)
    theme_font = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for group in (*theme.iter(theme_font + "majorFont"), *theme.iter(theme_font + "minorFont")):
        for font_tag in ("latin", "ea"):
            group.find(theme_font + font_tag).set("typeface", FONT_NAME)
    book.loaded_theme = ElementTree.tostring(theme, encoding="utf-8")
    book.properties.title = report.title
    font = ImageFont.truetype(str(font_path), 14)
    designs = [
        ("竞品总览", "产品定位与竞争差异", [(1, "产品定位与应用", [23, 63, 68]), (6, "竞争优势与不足", [23, 63, 68])]),
        ("功能对比", "核心功能与技术对比", [(2, "核心功能对比表", [21, 48, 48, 49])]),
        ("商业化", "商业模式、定价与商业进展", [(4, "商业模式与定价", [22, 49, 84])]),
        ("用户与机会", "用户反馈与市场机会", [(5, "用户评价与痛点", [25, 63, 65]), (7, "市场机会与验证方法", [25, 63, 65])]),
    ]
    for name, title, sections in designs:
        widths = sections[0][2]
        sheet = sheet_base(book, name, title, widths, report.dateline + "  来源编号见「量化与来源」。")
        row = 7
        for number, label, table_widths in sections:
            found = False
            for kind, block in blocks(report.sections[number].lines):
                if kind != "table":
                    continue
                if len(block.headers) != len(table_widths):
                    raise ValueError(f"第 {number} 节表格的列数与工作簿布局不一致")
                found = True
                row = add_excel_table(sheet, row, label, block, table_widths, font) + 2
            if not found:
                raise ValueError(f"报告第 {number} 节缺少可转为工作簿的表格")
        finish_sheet(sheet, row - 2, len(widths))

    widths = [22, 32, 21, 14, 15, 22, 42, 12]
    sheet = sheet_base(book, "量化与来源", "已披露指标与原始来源", widths, report.dateline)
    section_band(sheet, 7, "量化数据", len(widths))
    head = ["厂商", "指标", "期间", "数值", "单位", "证据状态", "统计口径", "来源"]
    for column, label in enumerate(head, 2):
        write_cell(sheet.cell(9, column), label, header=True)
    sheet.row_dimensions[9].height = 19
    for row, metric in enumerate(metrics, 10):
        value = metric.value
        if value is not None and metric.unit == "%":
            numeric = float(value / 100)
        elif value is not None:
            numeric = int(value) if value.as_tuple().exponent >= 0 else float(value)
        else:
            numeric = None
        cells = [metric.company, metric.name, metric.period, numeric, metric.unit,
                 metric.status, metric.scope, f"[{metric.source}]"]
        for column, cell_value in enumerate(cells, 2):
            write_cell(sheet.cell(row, column), cell_value, alternate=row % 2 == 0,
                       link=report.sources[metric.source] if column == 9 else None)
        sheet.cell(row, 6).alignment = Alignment(horizontal="center", vertical="center")
        if value is not None:
            places = max(0, -value.as_tuple().exponent)
            number_format = "#,##0" + ("." + "0" * places if places else "")
            sheet.cell(row, 5).number_format = number_format + ("%" if metric.unit == "%" else "")
        sheet.row_dimensions[row].height = row_height(cells, widths, font)
    stop = 9 + len(metrics)
    if metrics:
        sheet.auto_filter.ref = f"B9:I{stop}"
        sheet.freeze_panes = "D10"
    section_band(sheet, stop + 2, "来源索引", len(widths))
    for col, label in enumerate(("编号", "资料标题", "链接"), 2):
        write_cell(sheet.cell(stop + 4, col), label, header=True)
    for row, (ref, url) in enumerate(report.sources.items(), stop + 5):
        labels = [f"[{ref}]", report.source_labels.get(ref, ref), "打开原文"]
        for col, label in enumerate(labels, 2):
            write_cell(sheet.cell(row, col), label, alternate=row % 2 == 0, link=url if col == 4 else None)
        sheet.row_dimensions[row].height = row_height(labels, widths, font)
    finish_sheet(sheet, stop + 4 + len(report.sources), len(widths))
    book.save(destination)


def style_fonts(style, size: float, color: str, bold=False) -> None:
    style.font.name = FONT_NAME
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string(color)
    fonts = style.element.get_or_add_rPr().rFonts
    for attribute in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme", "csTheme"):
        fonts.attrib.pop(qn(f"w:{attribute}"), None)
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{attribute}"), FONT_NAME)


def word_styles(document) -> None:
    sizes = {
        "Normal": (10.5, TEXT, False),
        "Title": (28, INK, True),
        "Subtitle": (13, BLUE, False),
        "Heading 1": (15, INK, True),
        "List Bullet": (10.5, TEXT, False),
        "List Number": (10.5, TEXT, False),
        "Caption": (9, MUTED, False),
        "Header": (8.5, MUTED, False),
        "Footer": (8.5, MUTED, False),
        "资料日期": (9, MUTED, True),
        "对比表正文": (9.5, TEXT, False),
        "对比表表头": (9.5, WHITE, True),
    }
    for name, settings in sizes.items():
        if name not in document.styles:
            document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH).base_style = document.styles["Normal"]
        style = document.styles[name]
        style_fonts(style, *settings)
        formatting = style.paragraph_format
        formatting.space_before = Pt(0)
        formatting.space_after = Pt(6)
        formatting.line_spacing = 1.12
        formatting.widow_control = True
    for name in ("Title", "Subtitle", "Heading 1", "资料日期", "对比表表头"):
        document.styles[name].paragraph_format.keep_with_next = True
    for name in ("对比表正文", "对比表表头", "Caption"):
        document.styles[name].paragraph_format.space_after = Pt(2)
    document.styles["Heading 1"].paragraph_format.space_before = Pt(11)
    document.styles["Caption"].font.italic = False
    for element in document.styles["Title"].element.xpath("./w:pPr/w:pBdr"):
        element.getparent().remove(element)


def add_hyperlink(paragraph, label: str, url: str) -> None:
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = paragraph.add_run(label)
    run.font.color.rgb = RGBColor.from_string(BLUE)
    run.font.underline = True
    link.append(run._r)
    paragraph._p.append(link)


def rich_text(paragraph, text: str, sources: dict[str, str]) -> None:
    cursor = 0
    for match in INLINE.finditer(text):
        paragraph.add_run(text[cursor:match.start()])
        title, ref, direct_title, url, bold, code = match.groups()
        if ref or url:
            add_hyperlink(paragraph, title if ref else direct_title, sources[ref] if ref else url)
        else:
            run = paragraph.add_run(bold or code)
            run.bold = bool(bold)
        cursor = match.end()
    paragraph.add_run(text[cursor:])


def xml_element(element, tag: str, **attributes):
    child = OxmlElement(f"w:{tag}")
    for attribute, value in attributes.items():
        child.set(qn(f"w:{attribute}"), str(value))
    element.append(child)
    return child


def word_table(document, block: Table, sources: dict[str, str], width: float) -> None:
    cols = len(block.headers)
    patterns = {3: [0.18, 0.40, 0.42], 4: [0.19, 0.27, 0.27, 0.27]}
    fractions = patterns.get(cols, [1 / cols] * cols)
    table = document.add_table(rows=0, cols=cols)
    table.autofit = False
    for col, fraction in zip(table.columns, fractions):
        col.width = Inches(width * fraction)
    margins = xml_element(table._tbl.tblPr, "tblCellMar")
    for edge, size in (("top", 78), ("bottom", 67), ("left", 120), ("right", 120)):
        xml_element(margins, edge, w=size, type="dxa")
    borders = xml_element(table._tbl.tblPr, "tblBorders")
    for edge in ("top", "bottom", "insideH"):
        xml_element(borders, edge, val="single", sz="4", color=RULE)
    for row_index, values in enumerate([block.headers, *block.rows]):
        row = table.add_row()
        properties = row._tr.get_or_add_trPr()
        xml_element(properties, "cantSplit")
        if row_index == 0:
            xml_element(properties, "tblHeader")
        for cell, fraction, content in zip(row.cells, fractions, values):
            cell.width = Inches(width * fraction)
            background = INK if row_index == 0 else PALE if row_index % 2 == 0 else WHITE
            xml_element(cell._tc.get_or_add_tcPr(), "shd", val="clear", fill=background)
            paragraph = cell.paragraphs[0]
            paragraph.style = "对比表表头" if row_index == 0 else "对比表正文"
            rich_text(paragraph, content, sources)


def write_word(report: Report, charts: list[Chart], directory: Path, destination: Path) -> None:
    document = Document()
    word_styles(document)
    document.core_properties.title = report.title
    document.core_properties.subject = "产品定位、技术、商业化与市场机会"
    document.core_properties.author = ""
    section = document.sections[0]
    section.page_width, section.page_height = Inches(8.27), Inches(11.69)
    section.left_margin = section.right_margin = Inches(0.78)
    section.top_margin, section.bottom_margin = Inches(0.80), Inches(0.72)
    section.header_distance, section.footer_distance = Inches(0.35), Inches(0.36)
    section.header.paragraphs[0].text = "人形机器人  /  竞品调研" if "人形机器人" in report.title else "竞品调研"
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    xml_element(footer._p, "fldSimple", instr="PAGE")
    width = (section.page_width - section.left_margin - section.right_margin) / Inches(1)

    title, separator, subtitle = report.title.partition("：")
    document.add_paragraph(title, "Title")
    if separator:
        document.add_paragraph(subtitle, "Subtitle")
    for index, line in enumerate(report.opening):
        paragraph = document.add_paragraph(style="资料日期" if index == 0 else "Normal")
        rich_text(paragraph, line, report.sources)

    for index, chart in enumerate(charts, 1):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_before = Pt(4)
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.keep_with_next = True
        picture = paragraph.add_run().add_picture(str(directory / chart.file), width=Inches(width))
        picture._inline.docPr.set("descr", chart.title + "。" + chart.note)
        caption = document.add_paragraph(f"图 {index}　", "Caption")
        add_hyperlink(caption, chart.source_label, report.sources[chart.basis.source])

    for number, part in report.sections.items():
        heading = document.add_heading(part.title, level=1)
        if number == 1 and charts:
            heading.paragraph_format.page_break_before = True
        for kind, content in blocks(part.lines):
            if kind == "table":
                word_table(document, content, report.sources, width)
                continue
            paragraph = document.add_paragraph(style={
                "paragraph": "Normal", "bullet": "List Bullet", "number": "List Number",
            }[kind])
            rich_text(paragraph, content, report.sources)
    document.save(destination)


def generate(source: Path, config: Path, output: Path, font: Path | None, overwrite: bool) -> list[Path]:
    report = read_report(source)
    metrics, charts = extract_metrics(report, config)
    font_path = choose_font(font)
    names = [BOOK_NAME, DOC_NAME, *(chart.file for chart in charts)]
    targets = [output / name for name in names]
    if any(part.resolve() in {source.resolve(), config.resolve()} for part in targets):
        raise ValueError("输出不能覆盖输入报告或指标配置")
    output.mkdir(parents=True, exist_ok=True)
    lock = output / ".生成锁"
    try:
        with lock.open("x", encoding="utf-8") as lock_file:
            lock_file.write(str(os.getpid()))
    except FileExistsError as error:
        raise ValueError("此目录已有生成任务或遗留锁文件，请避免同时生成到同一目录") from error
    try:
        if any(part.is_dir() for part in targets):
            raise ValueError("输出文件名与目录同名，请换一个输出目录")
        existing = [part.name for part in targets if part.exists()]
        if existing and not overwrite:
            raise ValueError(f"以下结果文件已存在：{'、'.join(existing)}。用 --overwrite 重新生成。")
        with TemporaryDirectory(prefix=".生成中-", dir=output) as temp:
            stage = Path(temp)
            for chart in charts:
                render_chart(chart, stage / chart.file, report, font_path)
            write_excel(report, metrics, stage / BOOK_NAME, font_path)
            write_word(report, charts, stage, stage / DOC_NAME)
            publish(stage, targets)
    finally:
        lock.unlink()
    return targets


def publish(stage: Path, targets: list[Path]) -> None:
    backup_dir = stage / "backup"
    backup_dir.mkdir()
    backed_up: list[Path] = []
    written: list[Path] = []
    try:
        for target in targets:
            if target.exists():
                target.replace(backup_dir / target.name)
                backed_up.append(target)
        for target in targets:
            (stage / target.name).replace(target)
            written.append(target)
    except OSError:
        for target in written:
            target.unlink()
        for target in backed_up:
            (backup_dir / target.name).replace(target)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="九节竞品调研 Markdown。默认查找上一级匹配的机器人报告。")
    parser.add_argument("--config", type=Path, default=HERE / "指标配置.json", help="指标提取与图表配置")
    parser.add_argument("--output-dir", type=Path, default=HERE, help="生成文件的目录")
    parser.add_argument("--font", type=Path, help="中文图表字体文件，缺省使用本机已安装字体")
    parser.add_argument("--overwrite", action="store_true", help="替换同名输出成果")
    options = parser.parse_args()
    try:
        source = options.source
        if source is None:
            candidates = sorted(HERE.parent.glob("人形机器人竞品调研_*.md"))
            if len(candidates) != 1:
                raise ValueError("未定位到唯一的输入报告，请用 --source 指定。")
            source = candidates[0]
        results = generate(source, options.config, options.output_dir.resolve(), options.font, options.overwrite)
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation, re.error) as error:
        print(f"生成失败：{error}", file=sys.stderr)
        return 1
    print("\n".join(str(path) for path in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
