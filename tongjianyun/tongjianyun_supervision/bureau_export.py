"""Bureau registers share the same columns, provenance and sign-off fields in all formats."""

import io
import os
import subprocess
import tempfile
from html import escape
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import frappe
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision.bureau_sources import HEADERS, TITLES, stats

SIGN = "填报人签字 ______________　　 复核人签字 ______________　　 学校盖章 ______________　　 日期 ______________"
STYLE = """@page{size:A4 landscape;margin:10mm}
body{font-family:"Noto Sans CJK SC","Microsoft YaHei",sans-serif;margin:0;color:#172f31;font-size:14px}
section+section{page-break-before:always}
h1{text-align:center;letter-spacing:2px;font-size:24px;margin:0 0 12px}
p{margin:8px 0}strong{float:right;font-weight:500}
table{border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px;line-height:1.45}
th,td{padding:6px 4px;border:1px solid #889d97;word-break:break-all;white-space:pre-wrap}
th{background:#e6f1eb;color:#174738}
tr{page-break-inside:avoid}footer{page-break-inside:avoid;margin-top:30px;text-align:center}
small{color:#49615b}"""


def table(data):
    kind = data["kind"]
    heads = ["日期", "食堂", *HEADERS[kind], "填报情况", "异常及整改", "原单号"]
    body = [
        [
            r["date"],
            r["canteen"],
            *r["values"],
            r["status"],
            "、".join([*r["flags"], *filter(None, [r["task"], r["progress"]])]),
            r["source"],
        ]
        for r in data["rows"]
    ]
    a = stats(data["rows"])
    summary = f"应填 {a['due']}　已填 {a['filled']}　缺报 {a['missing']}　待填 {a['pending']}　明细 {a['count']} 行"
    caption = "　".join(
        [data["school"], data["start"] + " 至 " + data["end"], data["label"]]
    )
    return TITLES[kind], caption, summary, heads, body


def xlsx(data):
    return workbook(*table(data))


def workbook(title, caption, summary, headers, body):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.freeze_panes = "C5"
    sheet.print_title_rows = "1:4"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    for i, values in enumerate(
        [[title], [caption], [summary], headers, *body, [SIGN]], 1
    ):
        for j, value in enumerate(values, 1):
            cell = sheet.cell(i, j, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(
                wrap_text=True,
                vertical="center",
                horizontal="center" if i == 1 else "left",
            )
            if i in (1, 4):
                cell.font = Font(
                    name="微软雅黑",
                    size=16 if i == 1 else 11,
                    bold=True,
                    color="14513A",
                )
            if i == 4 or (i > 4 and i % 2 == 0):
                cell.fill = PatternFill("solid", fgColor="EDF6EF")
            if i == 4:
                sheet.column_dimensions[get_column_letter(j)].width = (
                    24 if j == len(headers) else 18
                )
        if len(values) == 1:
            sheet.merge_cells(
                start_row=i, end_row=i, start_column=1, end_column=len(headers)
            )
        sheet.row_dimensions[i].height = (
            34
            if len(values) == 1
            else min(405, 18 * (1 + max(len(str(v)) for v in values) // 8))
        )
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def printable(data):
    return print_table(*table(data), note="按填报任务去重统计，缺报行仅作提示，详见原单。")


def print_table(title, caption, summary, headers, body, note):
    # Split long narrative cells without omitting any lines. Repeat the headings on every sheet.
    pages = [[]]
    used = 0
    for line in body:
        chunks = [[v[i : i + 32] for i in range(0, len(v), 32)] for v in line]
        for i in range(max(map(len, chunks))):
            part = [v[i] if i < len(v) else "" for v in chunks]
            if i:
                part[0] = part[0] or "（续）"
            size = max(len(v) // 5 + v.count("\n") + 1 for v in part) + 1
            if used and used + size > 35:
                pages.append([])
                used = 0
            used += size
            pages[-1].append(part)
    head = "".join("<th>" + escape(v) + "</th>" for v in headers)
    content = []
    for n, lines in enumerate(pages, 1):
        rows = "".join(
            "<tr>" + "".join("<td>" + escape(v) + "</td>" for v in row) + "</tr>"
            for row in lines
        )
        content.append(f"""<section><h1>{title}</h1><p><strong>第 {n} / {len(pages)} 页</strong>{escape(caption)}</p>
        <p>{escape(summary)}　<small>{escape(note)}</small></p>
        <table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table><footer>{SIGN}</footer></section>""")
    return f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{title}</title><style>{STYLE}</style><body>{"".join(content)}</body></html>'


def pdf(data):
    return pdf_from_html(printable(data))


def pdf_from_html(markup):
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / "report.pdf"
        try:
            subprocess.run(
                [
                    "wkhtmltopdf",
                    "-q",
                    "--disable-local-file-access",
                    "--disable-javascript",
                    "--no-images",
                    "-O",
                    "Landscape",
                    "-s",
                    "A4",
                    "-",
                    str(target),
                ],
                input=markup.encode(),
                env=dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=td),
                cwd=td,
                capture_output=True,
                check=True,
                timeout=40,
            )
            content = target.read_bytes()
        except (OSError, subprocess.SubprocessError):
            frappe.throw("PDF 生成失败，请使用打印预览另存为 PDF。")
        c.require(content.startswith(b"%PDF-"), "未生成有效 PDF。")
        return content


def pack(reports, mode):
    from werkzeug.utils import secure_filename

    c.require(reports and mode in ("xlsx", "pdf", "print"), "请选择报表及输出方式。")
    c.require(
        sum(len(r["rows"]) for r in reports) <= (5000 if mode == "xlsx" else 800)
        and len(reports) <= 20,
        "请缩小导出范围，每批最多 20 校，Excel 5000 行，打印及 PDF 800 行。",
    )
    if mode == "print":
        c.require(len(reports) == 1, "请选择一所学校打印。")
        return "print", printable(reports[0])
    render = xlsx if mode == "xlsx" else pdf
    if len(reports) == 1:
        return mode, render(reports[0])
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as zipfile:
        for n, data in enumerate(reports, 1):
            label = "".join(v for v in data["school"] if v.isalnum())[
                :60
            ] or secure_filename(data["company"])
            zipfile.writestr(
                f"{n:02d}_{label}_{TITLES[data['kind']]}.{mode}", render(data)
            )
            c.require(buf.tell() < 20 * 1024 * 1024, "导出文件过大，请缩小范围。")
    return "zip", buf.getvalue()
