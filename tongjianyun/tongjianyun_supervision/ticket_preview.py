"""Page-by-page raster previews. The source file and its metadata never leave this module."""

import base64
from io import BytesIO
import math
from threading import Lock

import frappe
from PIL import Image, ImageOps

from tongjianyun.canteen_ops.common import require

_RENDER = Lock()
EDGE = 1800


def _jpeg(img):
    img.thumbnail((EDGE, EDGE))
    if img.mode in ("RGBA", "LA") or img.info.get("transparency") is not None:
        foreground = img.convert("RGBA")
        img = Image.new("RGB", foreground.size, "white")
        img.paste(foreground, mask=foreground.getchannel("A"))
    out = BytesIO()
    img.convert("RGB").save(out, format="JPEG", quality=87)
    return base64.b64encode(out.getvalue()).decode("ascii")


def render(raw, mime, page):
    require(
        str(page).isascii() and str(page).isdigit() and len(str(page)) <= 6 and int(page) > 0, "无效页码。"
    )
    page = int(page)
    try:
        if mime == "application/pdf":
            import pypdfium2 as pdfium

            # PDFium calls in a single process must be serialized, including page cleanup.
            with _RENDER, pdfium.PdfDocument(raw) as document:
                count = len(document)
                require(page <= count, "超出文档页数。")
                sheet = document[page - 1]
                try:
                    width, height = sheet.get_size()
                    require(
                        all(math.isfinite(d) and 0 < d <= 100000 for d in (width, height)), "页面尺寸异常。"
                    )
                    bitmap = sheet.render(scale=min(3, EDGE / max(width, height)))
                    try:
                        data = _jpeg(bitmap.to_pil())
                    finally:
                        bitmap.close()
                finally:
                    sheet.close()
        else:
            count = 1
            require(page == 1, "图片只有一页。")
            with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as img:
                require(img.width * img.height <= 25000000, "图片过大，无法预览。")
                data = _jpeg(ImageOps.exif_transpose(img))
    except frappe.ValidationError:
        raise
    except Exception:
        frappe.throw("无法预览此文件，请核对格式、内容或加密状态。")
    return dict(page=page, pages=count, content=data)
