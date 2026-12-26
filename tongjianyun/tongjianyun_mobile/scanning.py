"""Resolve printed labels within the active canteen. Never open a scanned URL or mutate a record."""

from urllib.parse import unquote, urlsplit

import frappe
from frappe.utils import get_url

from tongjianyun.canteen_ops import common as c, inventory
from tongjianyun.tongjianyun_patrol import media
from . import access as a, journal, stock

UNKNOWN = "本食堂未找到可查看的记录，请核对标签、食堂和岗位。"


def frame(photo):
    c.require(isinstance(photo, str), "请拍摄清晰的单张照片。")
    return media.sanitize(media.decode(photo.split(",", 1)[-1]))


def decode(photo):
    raw = frame(photo)
    from io import BytesIO

    from PIL import Image

    try:
        import zxingcpp
    except ImportError:
        try:
            import cv2
            import numpy
        except ImportError:
            frappe.throw("服务器未安装扫码组件，请使用设备扫码或手动输入。")
        image = cv2.imdecode(numpy.frombuffer(raw, numpy.uint8), cv2.IMREAD_GRAYSCALE)
        try:
            value = cv2.QRCodeDetector().detectAndDecode(image)[0]
        except (UnicodeDecodeError, cv2.error):
            value = ""
    else:
        with Image.open(BytesIO(raw)) as image:
            tags = {
                r.text
                for r in zxingcpp.read_barcodes(image, return_errors=False)
                if r.valid
            }
        c.require(len(tags) <= 1, "发现多个标签，请对准一个标签拍摄。")
        value = next(iter(tags), "")
    c.require(value, "未识别到清晰条码，请对准标签重拍或输入编号。")
    return value


def _parse(raw, host):
    c.require(
        isinstance(raw, str) and 0 < len(raw.strip()) <= 600 and raw.isprintable(),
        "请扫描有效的工作标签。",
    )
    value = raw.strip()
    # Older desk labels contain a form URL. Extract the document name, never follow the link.
    if "://" in value or value.startswith("/"):
        try:
            parts = urlsplit(value)
        except ValueError:
            frappe.throw(UNKNOWN)
        path = unquote(parts.path).strip("/").split("/")
        c.require(
            parts.scheme in ("", "http", "https")
            and not value.startswith("//")
            and (not parts.netloc or parts.netloc.lower() == host.lower())
            and len(path) == 3
            and path[0] in ("app", "desk")
            and path[1] == "tongjianyun-food-sample"
            and not parts.query
            and not parts.fragment,
            UNKNOWN,
        )
        kind, key = "SAMPLE", path[-1]
    elif value.startswith("TGY-"):
        kind, _, key = value[4:].partition(":")
        c.require(kind in ("MEAL", "FOOD", "SAMPLE", "DEVICE", "PLACE"), UNKNOWN)
    else:
        kind, key = "", value
    c.require(0 < len(key) <= 140 and key.isprintable(), UNKNOWN)
    return kind, key


def _meal(ctx, doc):
    c.permission("accept" in ctx.actions and doc, UNKNOWN)
    doc = a.checked(ctx, c.DELIVERY, doc)
    doc.check_permission("read")
    c.permission(doc.docstatus == 1, UNKNOWN)
    rows = stock.deliveries(ctx)
    opened = next(
        (r for r in rows if r.get("inspect") and r["title"] == doc.name), None
    )
    new = any(not r.get("inspect") and r["id"] == doc.name for r in rows)
    return dict(
        title="配送批次 · " + doc.name,
        state=opened["state"] if opened else "待验收" if new else doc.progress,
        fields={
            "供应商": doc.supplier,
            "预计送达": doc.expected_on,
            "采购单": doc.purchase_order,
            "配送明细": f"{len(doc.items)} 行",
        },
        kind="accept",
        key=opened["id"] if opened else "",
        token="TGY-MEAL:" + doc.qr_token if new and doc.qr_token else "",
        button="继续验收" if opened else "核对随货码" if new else "查看验收批次",
    )


def _sample(ctx, name):
    c.permission("sample" in ctx.actions, UNKNOWN)
    doc = a.checked(ctx, c.SAMPLE, name)
    doc.check_permission("read")
    c.permission(doc.docstatus == 1, UNKNOWN)
    due = not doc.disposed_at and doc.dispose_after and doc.dispose_after <= ctx.now
    dispose = due and doc.has_permission("write")
    return dict(
        title=(
            doc.external_dish
            or frappe.db.get_value("BOM", doc.dish, "item_name")
            or doc.dish
            or name
        ),
        state="已处置" if doc.disposed_at else "待处置" if due else "留样中",
        fields={
            "留样单": name,
            "餐次": doc.meal_type,
            "重量": f"{doc.weight} g",
            "存放": doc.storage_location,
            "留样时间": doc.sampled_at,
            "到期": doc.dispose_after,
            "处置时间": doc.disposed_at or "尚未处置",
        },
        day=str(doc.meal_date),
        kind="sample",
        target=name,
        button="核对到期处置" if dispose else "查看留样记录",
    )


def _device(ctx, key):
    c.permission("devices" in ctx.actions, UNKNOWN)
    row = next((x for x in journal.recent(ctx)["devices"] if x["id"] == key), None)
    state = (
        "在线"
        if row and row["online"]
        else "未接入"
        if not row or not row["seen"]
        else "离线"
    )
    zone = ""
    if ctx.manager and "Page:canteen-cockpit" not in ctx.denied:
        from .management import registered

        try:
            device = next(
                (x for x in registered(ctx) if x["id"] == key and x["enabled"]), None
            )
        except frappe.PermissionError:
            frappe.clear_last_message()
            device = None
        if device:
            row, state, zone = device, device["state"], device["zone"]
    c.permission(bool(row), UNKNOWN)
    return dict(
        title=row["title"],
        state=state,
        kind="devices",
        button="查看设备与读数",
        fields={
            "类型": row["kind"],
            "点位": zone or "—",
            "最后上报": row.get("seen") or row.get("at") or "—",
        },
    )


def _food(ctx, key):
    c.permission("inventory" in ctx.actions, UNKNOWN)
    codes = {key}
    codes.update(
        frappe.get_all(
            "Item Barcode",
            filters={"barcode": key, "parenttype": "Item"},
            pluck="parent",
        )
    )
    items = stock.catalog(ctx, sorted(codes))
    c.require(len(items) <= 1, "条码对应多个食材，请在实时库存中按名称核对。")
    c.permission(items, UNKNOWN)
    code, food = next(iter(items.items()))
    rows = [row for row in stock.balances(ctx) if row["code"] == code]
    lots = []
    if (
        "history" in ctx.actions
        and "DocType:" + a.PR not in ctx.denied
        and frappe.has_permission(a.PR, "read")
    ):
        available, sources = inventory.lot_balances(
            inventory.live_movements(ctx.co, canteen=ctx.id, item_codes=[code])
        )
        for (store, lot, origin), qty in available.items():
            if qty <= 0 or store not in ctx.stores:
                continue
            r = sources[lot, origin]
            lots.append(
                dict(
                    title=r.receipt_trace_no or r.lot_number or "入库追溯",
                    detail=f"{store} · {float(qty):g} {food['unit']} · 有效期至 {r.expires_on or '未记录'}",
                    info=" · ".join(
                        x for x in (r.supplier, origin or r.supplement) if x
                    ),
                )
            )
    return dict(
        title=food["name"],
        state="食材溯源",
        kind="inventory",
        code=code,
        button="查看实时库存",
        fields={
            "编码": code,
            **{r["store"]: f"{r['qty']:g} {food['unit']}" for r in rows},
        }
        if rows
        else {"编码": code, "库存": "本食堂暂无库存记录"},
        rows=lots,
    )


@frappe.whitelist(methods=["POST"])
def resolve(company, canteen, code="", photo=""):
    ctx = a.context(company, canteen)
    a.require_feature(ctx, "scan")
    from .management import origin

    raw = decode(photo) if photo else code
    legacy = urlsplit(get_url(allow_header_override=False)).netloc
    host = urlsplit(origin()).netloc
    kind, key = _parse(
        raw,
        legacy
        if isinstance(raw, str)
        and raw.startswith(("https://" + legacy + "/", "http://" + legacy + "/"))
        else host,
    )
    if kind == "PLACE":
        a.require_feature(ctx, "places")
        title = ctx.policy.get("places", {}).get(key)
        c.permission(title and "daily" in ctx.actions, UNKNOWN)
        return dict(
            title=title,
            state="场所检查",
            fields={"学校": ctx.co, "检查日期": str(ctx.today)},
            kind="daily",
            place=key,
            day=str(ctx.today),
            button="开始日管控检查",
        )
    if kind == "DEVICE":
        return _device(ctx, key)
    if kind == "SAMPLE" or (
        not kind
        and "sample" in ctx.actions
        and frappe.db.exists(c.SAMPLE, dict(ctx.filters, name=key))
    ):
        return _sample(ctx, key)
    if kind in ("", "MEAL") and "accept" in ctx.actions:
        doc = frappe.db.get_value(
            c.DELIVERY, dict(ctx.filters, qr_token=key, docstatus=1), "name"
        )
        if doc or kind == "MEAL":
            return _meal(ctx, doc)
    c.permission(kind in ("", "FOOD"), UNKNOWN)
    return _food(ctx, key)
