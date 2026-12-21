import hashlib
import json
import secrets
import re

from datetime import timedelta
from io import BytesIO
from urllib.parse import urlencode

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_url, getdate, today

from tongjianyun.canteen_ops import publication_data as data
from tongjianyun.canteen_ops.common import CANTEEN, WEEK, permission, require
from tongjianyun.canteen_ops.meal_operations import OPINION, PUBLIC, menu_lines, permitted


@frappe.whitelist(methods=["GET"])
def publication_source(company, canteen, meal_week=None):
    """Resolve the public-facing menu exactly as publication validation will."""
    scope = frappe.get_doc({"doctype": PUBLIC, "company": company, "canteen": canteen, "meal_week": meal_week})
    permission(frappe.has_permission(PUBLIC, "read") and permitted(scope))
    site = frappe.db.get_value(CANTEEN, canteen, ["company", "disabled", "service_mode", "canteen_name"], as_dict=True)
    require(site and site.company == company and not site.disabled, "请选择本园所的启用食堂。")
    result = dict(canteen_name=site.canteen_name, service_mode=site.service_mode, meals=[])
    if meal_week:
        week = frappe.get_doc(WEEK, meal_week)
        week.check_permission("read")
        require(week.company == company and week.docstatus == 1, "请选择本园所已审核的周食谱。")
        result.update(start=str(week.week_start), title=week.title, meals=menu_lines(scope))
    return result


def pending_publication(site, monday, week_name=None):
    """Return the editable publication for this canteen/week, or defaults for a new draft."""
    scope = dict(company=site.company, canteen=site.name, week_start=str(monday))
    current = frappe.db.get_value(PUBLIC, {**scope, "docstatus": ("<", 2)}, ["name", "docstatus"], as_dict=True)
    if current:
        if current.docstatus == 0 and frappe.has_permission(PUBLIC, "write", doc=current.name):
            return dict(kind="form", doctype=PUBLIC, name=current.name, label="继续办理公示")
        return None
    if site.service_mode != "园外供餐":
        if not (week_name and frappe.has_permission(WEEK, "read", doc=week_name)
                and frappe.db.get_value(WEEK, week_name, "docstatus") == 1):
            return None
        scope["meal_week"] = week_name
    if not frappe.has_permission(PUBLIC, "create"):
        return None
    draft = frappe.new_doc(PUBLIC)
    draft.update(scope)
    if permitted(draft) and frappe.has_permission(PUBLIC, "create", doc=draft):
        return dict(kind="new", doctype=PUBLIC, defaults=scope, label="准备本周食谱公示")


@frappe.whitelist(methods=["GET"])
def upcoming_publications():
    permission(frappe.has_permission(PUBLIC, "read"))
    day = getdate(today())
    monday = day - timedelta(days=day.weekday())
    weeks = [monday, monday + timedelta(days=7)]
    dates = ["in", weeks]
    rows = frappe.get_list(PUBLIC, filters={"week_start": dates, "docstatus": ["<", 2]},
                           fields=["name", "company", "canteen", "week_start", "meal_week", "docstatus", "public_key"],
                           limit_page_length=0)
    existing = {(r.canteen, r.week_start) for r in rows}
    if frappe.has_permission(PUBLIC, "create") and frappe.has_permission(WEEK, "read"):
        sources = frappe.get_list(WEEK, filters={"week_start": dates, "docstatus": 1},
                                  fields=["name", "company", "custom_tjy_canteen", "week_start"], limit_page_length=0)
        for source in sources:
            site = source.custom_tjy_canteen
            candidate = frappe._dict(doctype=PUBLIC, company=source.company, canteen=site,
                                     week_start=source.week_start, meal_week=source.name)
            if site and (site, source.week_start) not in existing and permitted(frappe.get_doc(dict(candidate))):
                rows.append(candidate)
    for row in rows:
        row["period_label"] = "本周" if getdate(row.week_start) == monday else "下周"
    return sorted(rows, key=lambda row: (row.week_start, row.company, row.canteen))


@frappe.whitelist(methods=["GET"])
def download_qr(name):
    pub = frappe.get_doc(PUBLIC, name)
    pub.check_permission("read")
    require(pub.docstatus == 1 and pub.public_key, "请先发布食谱。")
    _published(pub.public_key)
    return _qr(pub.public_key, f"meal-menu-{pub.week_start}.png")


def _qr(key, filename):
    import pyqrcode
    from PIL import Image, ImageDraw

    url = get_url("/meal_family") + "?" + urlencode({"key": key})
    matrix = pyqrcode.create(url, error="M").code
    size = len(matrix) + 8
    image = Image.new("1", (size, size), color=1)
    ink = ImageDraw.Draw(image)
    for y, row in enumerate(matrix, 4):
        for x, dark in enumerate(row, 4):
            if dark:
                ink.point((x, y), fill=0)
    buffer = BytesIO()
    image.resize((size * 10, size * 10), Image.Resampling.NEAREST).save(buffer, format="PNG")
    frappe.local.response.update(type="download", filename=filename,
                                 filecontent=buffer.getvalue(), content_type="image/png")


def _find_publication(key):
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32,80}", key):
        return None
    name = frappe.db.get_value(PUBLIC, {"public_key": key, "docstatus": 1})
    fixed = not name
    if fixed:
        name = data.resolve_channel(key)
    if not name:
        return None
    pub = frappe.get_doc(PUBLIC, name)
    if not fixed and not secrets.compare_digest(pub.public_key or "", key):
        return None
    if pub.docstatus != 1 or (pub.meal_week and frappe.db.get_value(WEEK, pub.meal_week, "docstatus") != 1):
        return None
    return pub


def _published(key):
    pub = _find_publication(key)
    require(pub, "这份食谱公示当前无法查看，请向园方索取最新链接或二维码。")
    return pub


def refresh_publication(doc, method=None):
    for name in frappe.get_all(PUBLIC, filters={"meal_week": doc.meal_week, "docstatus": 1}, pluck="name"):
        pub = frappe.get_doc(PUBLIC, name, for_update=True)
        snapshot = menu_lines(pub)
        reason = "已撤回本次调整" if doc.docstatus == 2 else (
            doc.get("custom_tjy_family_notice") or ("调整本餐供餐安排" if doc.get("service_suspended") else "调整本餐菜单或带量"))
        data.revised(pub, snapshot, f"{doc.meal_date} {doc.meal_type} · {reason}")



@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=8, seconds=600)
def send_opinion(key, category, opinion, menu_detail=None, edition=None, feedback_kind="一般反馈"):
    require(feedback_kind in ("一般反馈", "建议", "投诉"), "请选择反馈性质。")
    from tongjianyun.canteen_ops.meal_operations import family_submission
    pub = _published(key)
    if edition or key != pub.public_key:
        require(edition == _stamp(pub), "公示内容已有更新，请刷新后核对餐次。")
    require(category in ("菜品与营养", "食品安全", "供餐服务") and isinstance(opinion, str)
            and 1 <= len(opinion.strip()) <= 1500, "请选择类别，并填写1500字以内的意见。")
    if menu_detail:
        valid = {f"{r['date']} · {r['slot']} · {r['menu']}" for r in json.loads(pub.public_menu or "[]")}
        require(menu_detail in valid, "请选择当前公示中的餐次或菜品。")
    token = secrets.token_urlsafe(32)
    doc = frappe.get_doc({"doctype": OPINION, "company": pub.company, "canteen": pub.canteen,
        "publication": pub.name, "service_date": today(), "category": category, "feedback_kind": feedback_kind, "opinion": opinion.strip(), "menu_detail": menu_detail or None,
        "receipt_hash": hashlib.sha256(token.encode()).hexdigest()})
    context = family_submission.set(True)
    try:
        doc.insert(ignore_permissions=True)
        if feedback_kind == "投诉":
            from tongjianyun.tongjianyun_supervision import regional_complaints
            regional_complaints.from_family(doc)
    finally:
        family_submission.reset(context)
    return token


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=600)
def read_reply(key, receipt):
    pub = _published(key)
    require(isinstance(receipt, str) and 32 <= len(receipt) <= 80, "请输入有效回执码。")
    row = frappe.db.get_value(OPINION, {"receipt_hash": hashlib.sha256(receipt.encode()).hexdigest(),
        "publication": pub.name, "docstatus": ["<", 2]}, ["docstatus", "reply", "name", "complaint_id"], as_dict=True)
    require(row, "这份食谱下没有找到该回执。请打开提交意见时的食谱，核对完整回执码后再查询。")
    if row.complaint_id:
        from tongjianyun.tongjianyun_supervision.regional_complaints import DT
        case = frappe.db.get_value(DT, dict(name=row.complaint_id, opinion_id=row.name, company=pub.company,
            canteen=pub.canteen), ["stage", "reply"], as_dict=True)
        if case:
            return "投诉" + case.stage + ("。园方答复：" + case.reply if case.reply else "。")
    return row.reply if row.docstatus == 1 else "已收到，正在办理。"


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=600)
def current_revision(key):
    return _published(key).public_revision or 1


def _stamp(pub):
    return hashlib.sha256(f"{pub.public_key}/{pub.public_revision or 1}".encode()).hexdigest()[:20]


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=600)
def version(key):
    pub = _find_publication(key)
    return _stamp(pub) if pub else "unavailable"


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=45, seconds=60)
def viewed(key, edition):
    pub = _find_publication(key)
    if not pub or _stamp(pub) != edition:
        return
    if not frappe.db.exists(data.EDITION, pub.name):
        c_doc = frappe.get_doc(PUBLIC, pub.name, for_update=True)
        if c_doc.docstatus != 1 or _stamp(c_doc) != edition:
            return
        if not frappe.db.get_value(data.EDITION, pub.name, "name", for_update=True):
            data.save_edition(pub, views=0)
    frappe.db.sql("UPDATE `tabTongjianyun Menu Edition` SET views=COALESCE(views,0)+1 WHERE name=%s", pub.name)


def public_view(key):
    pub = _find_publication(key)
    if not pub:
        return None
    edition = data.get_edition(pub.name)
    return dict(company=pub.company, start=str(pub.week_start), operator=pub.operator_name, origins=pub.origins,
                edition=_stamp(pub), history=json.loads(edition.history or "[]"), extras=json.loads(edition.extras or "{}"),
                revision=pub.public_revision or 1, change_notice=pub.change_notice, additives=pub.additives, meals=json.loads(pub.public_menu or "[]"))
