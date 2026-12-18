"""Validate the official workbook layout and keep originals out of public files."""

import base64
import binascii
import io
import zipfile
from decimal import Decimal

import frappe
from tongjianyun.canteen_ops.common import require
from tongjianyun.nutrition_math import positive

HEADER = ("食材编码", "食材名称", "库存单位", "指导单价（未税）")
MAX_ROWS = 3000


def decode(encoded, limit):
    require(isinstance(encoded, str) and 0 < len(encoded) <= (limit + 2) * 4 // 3 + 4, "请检查文件大小。")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        frappe.throw("无法读取文件，请重新选择。")
    require(0 < len(raw) <= limit, "文件超过大小限制。")
    return raw


def original(encoded, kind):
    if not encoded and not kind:
        return ""
    raw = decode(encoded, 3 * 1024 * 1024)
    require(isinstance(kind, str) and kind in ("pdf", "png", "jpg"), "只支持 PDF、PNG、JPEG 原件。")
    if kind == "pdf":
        require(raw.startswith(b"%PDF-") and b"%%EOF" in raw[-1024:], "请上传有效的 PDF 文件。")
    else:
        from PIL import Image

        try:
            with Image.open(io.BytesIO(raw)) as image:
                require(
                    image.format == ("PNG" if kind == "png" else "JPEG")
                    and image.width * image.height <= 25000000,
                    "图片格式或大小不符合要求。",
                )
                image.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            frappe.throw("无法识别图片。")
    return encoded


def workbook(items, header=HEADER, title="指导价"):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.freeze_panes = "A2"
    ws.append(header)
    for cell in ws[1]:
        cell.fill = PatternFill(patternType="solid", fgColor="176845")
        cell.font = Font(color="FFFFFF", bold=True)
    for col, width in zip("ABCD", (32, 40, 16, 24), strict=True):
        ws.column_dimensions[col].width = width
    for idx, item in enumerate(sorted(items, key=lambda x: x["code"]), 2):
        ws.append([item["code"], item["title"], item["unit"], None])
        for col in range(1, 4):
            ws.cell(idx, col).data_type = "s"
    output = io.BytesIO()
    wb.save(output)
    return base64.b64encode(output.getvalue()).decode("ascii")


def parse(encoded, items, header=HEADER):
    from openpyxl import load_workbook

    raw = decode(encoded, 2 * 1024 * 1024)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(
                len(z.infolist()) <= 100 and sum(x.file_size for x in z.infolist()) <= 16000000,
                "文件过大，请使用下载的模板。",
            )
            require(
                not any("vbaproject" in n.lower() or "externallinks" in n.lower() for n in z.namelist()),
                "模板不支持宏和外部链接。",
            )
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            require(len(book.worksheets) == 1, "请只保留一个价格工作表。")
            ws = book.worksheets[0]
            ws.reset_dimensions()
            rows = []
            for i, cells in enumerate(ws.iter_rows(), 1):
                require(i <= MAX_ROWS + 1 and len(cells) <= 4, "请使用四列模板，最多 3000 行。")
                require(
                    not any(c.data_type in ("f", "e") for c in cells),
                    f"第 {i} 行有公式或错误值，请粘贴为数值。",
                )
                rows.append(tuple(c.value for c in cells))
        finally:
            book.close()
    except frappe.ValidationError:
        raise
    except Exception:
        frappe.throw("文件无法读取，请使用未加密的 .xlsx 模板。")
    require(rows and rows[0] == header, "表头与模板不一致，请下载最新模板。")
    return validate(rows[1:], items)


def validate(rows, items):
    catalog = {r["code"]: r for r in items}
    result = {}
    for idx, row in enumerate(rows, 2):
        if len(row) < 4 or row[3] in ("", None):
            continue
        code, title, unit, rate = row
        code = str(code)
        item = catalog.get(code)
        require(
            item and item["title"] == title and item["unit"] == unit,
            f"第 {idx} 行食材编码、名称或库存单位不符。",
        )
        require(code not in result, f"第 {idx} 行食材重复。")
        price = positive(rate)
        require(
            price and price <= Decimal("1000000") and price.as_tuple().exponent >= -6,
            f"第 {idx} 行须填写正数单价，最多六位小数。",
        )
        result[code] = dict(**item, rate=format(price, "f"))
    require(result, "请至少填写一项单价，空白价格会跳过。")
    return list(result.values())
