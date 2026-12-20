"""School entries are versioned per service day. Never manufacture zero-activity reports."""

import base64
import json
import re
from datetime import date
from hashlib import sha256

import frappe
from frappe.utils import getdate, now_datetime, today
from frappe.utils.file_manager import save_file

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    alarm_input,
    diet_files,
    directory,
    regional_board as board,
)

DT = "Tongjianyun Safety Ledger"
FORMS = {
    "清洗消毒": ["时间", "场所或器具", "消毒方式", "时长或浓度", "检查结果", "经办人"],
    "食品添加剂使用": ["时间", "添加剂名称", "批号", "菜品", "用量（克）", "经办人"],
    "餐厨废弃物处理": [
        "时间",
        "废弃物类别",
        "重量（千克）",
        "处置方式",
        "接收单位",
        "经办人",
    ],
    "废油脂处理": [
        "时间",
        "油脂类别",
        "重量（千克）",
        "处置方式",
        "接收单位",
        "经办人",
    ],
}


def local_sites():
    from tongjianyun.tongjianyun_supervision import menu_access

    user = frappe.session.user
    if user == "Guest" or not frappe.db.table_exists(DT):
        return {}
    filters = {"disabled": 0}
    if user != "Administrator" and not roles.is_app_admin(user):
        assigned = set(frappe.get_roles(user))
        if assigned.intersection(
            (*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES)
        ) or not assigned.intersection((roles.SAFETY, roles.DIRECTOR, roles.KITCHEN)):
            return {}
        blocked, _ = menu_access.restrictions()
        schools = business_admin.allowed_companies(user) - blocked.get(
            "Page:school-ledgers", set()
        )
        if not schools:
            return {}
        filters["company"] = board._inside(schools)
        sites = c.allowed_values(c.CANTEEN, user)
        if sites:
            filters["name"] = board._inside(sites)
    return {
        r.name: dict(company=r.company, title=r.canteen_name or r.name)
        for r in board._rows(c.CANTEEN, filters, "name company canteen_name")
    }


def digest(*parts):
    return sha256(json.dumps(parts, default=str).encode()).hexdigest()


def clean(value, size=100, optional=False):
    c.require(
        isinstance(value, str)
        and (value.strip() or optional)
        and len(value.strip()) <= size
        and not re.search(r"[<>\x00-\x1f]|://", value),
        "请填写有效的简短文字，勿使用链接或特殊字符。",
    )
    return value.strip()


def content(kind, entries, no_activity, reason):
    c.require(kind in FORMS, "台账类型无效。")
    if no_activity:
        c.require(
            kind != "清洗消毒" and entries == [],
            "清洗消毒需要记录实际操作，未发生时不能同时填写明细。",
        )
        return {"reason": clean(reason, 200), "entries": []}
    c.require(
        isinstance(entries, list) and 1 <= len(entries) <= 80,
        "请填写 1 至 80 条操作明细。",
    )
    result = []
    for entry in entries:
        c.require(
            isinstance(entry, list) and len(entry) == len(FORMS[kind]),
            "请补全每条记录。",
        )
        line = [clean(val) for val in entry]
        c.require(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", line[0]), "请填写时分。")
        if kind != "清洗消毒":
            i = 4 if kind == "食品添加剂使用" else 2
            c.require(
                re.fullmatch(r"\d{1,7}(?:\.\d{1,4})?", line[i]) and float(line[i]) > 0,
                "用量或重量应大于零，最多四位小数。",
            )
        else:
            c.require(line[4] in ("正常", "异常"), "请选择检查结果。")
        result.append(line)
    return dict(entries=result, reason="")


def check_date(value):
    try:
        day = date.fromisoformat(value)
    except (ValueError, TypeError):
        frappe.throw("请选择业务日期。")
    c.require(day <= getdate(today()), "不能提前填写未来台账。")
    return day


def _site(canteen):
    sites = local_sites()
    c.permission(canteen in sites)
    return sites[canteen]["company"]


def _get(company, canteen, day, kind, lock=False):
    name = frappe.db.get_value(
        DT, {"record_key": digest(company, canteen, day, kind)}, "name"
    )
    if name:
        d = frappe.get_doc(DT, name, for_update=lock)
        c.permission(
            (d.company, d.canteen, str(d.service_date), d.kind)
            == (company, canteen, str(day), kind)
        )
        return d


@frappe.whitelist(methods=["GET"])
def dashboard(canteen="", day=""):
    sites = local_sites()
    c.permission(sites, "当前账号没有可填报的食堂。")
    canteen = canteen or sorted(sites)[0]
    c.permission(canteen in sites)
    when = check_date(day or today())
    rows = {}
    for kind in FORMS:
        d = _get(sites[canteen]["company"], canteen, when, kind)
        if d:
            rows[kind] = dict(
                id=d.name,
                version=str(d.modified),
                reported=str(d.reported_at)[:16],
                photo=bool(d.evidence),
                exception=d.exception or "",
                revisions=len(json.loads(d.history or "[]")),
                **json.loads(d.details),
            )
    return dict(
        sites=sites,
        canteen=canteen,
        day=str(when),
        today=today(),
        forms=FORMS,
        rows=rows,
    )


def photo(doc):
    c.require(doc.evidence, "暂无留存图片。")
    f = frappe.get_doc("File", doc.evidence)
    c.permission(
        f.is_private
        and f.attached_to_doctype == DT
        and f.attached_to_name == doc.name
        and (f.file_url or "").startswith("/private/files/")
    )
    c.require((f.file_size or 0) <= 10 * 1024 * 1024, "图片过大。")
    return base64.b64encode(
        alarm_input.normalized(f.get_content(), preview=True)
    ).decode("ascii")


@frappe.whitelist(methods=["POST"])
def image(canteen, day, kind):
    doc = _get(_site(canteen), canteen, check_date(day), kind)
    c.permission(doc)
    directory._event("本校查看台账图片", doc.name, kind, doc.company)
    return photo(doc)


@frappe.whitelist(methods=["POST"])
def save(canteen, day, kind, data, version="", picture=""):
    directory._locked()
    company = _site(canteen)
    when = check_date(day)
    payload = frappe.parse_json(data) if isinstance(data, str) else data
    c.require(isinstance(payload, dict), "请核对填报内容。")
    idle = payload.get("idle") is True
    detail = content(kind, payload.get("entries"), idle, payload.get("reason"))
    issue = clean(payload.get("exception", ""), 300, True)
    if kind == "清洗消毒" and any(row[4] == "异常" for row in detail["entries"]):
        c.require(issue, "请说明消毒异常及处理情况。")
    if when == getdate(today()):
        c.require(
            all(
                row[0] <= now_datetime().strftime("%H:%M") for row in detail["entries"]
            ),
            "不能提前登记尚未执行的操作。",
        )
    doc = _get(company, canteen, when, kind, True)
    c.require(
        version == (str(doc.modified) if doc else ""),
        "记录已更新，请刷新核对后再填报。",
    )
    if doc:
        history = json.loads(doc.history or "[]")
        history.append(
            {
                k: str(doc.get(k) or "")
                for k in ("modified", "reporter", "details", "exception", "evidence")
            }
            | {"change": clean(payload.get("change"), 200)}
        )
        doc.history = json.dumps(history, ensure_ascii=False)
        if idle != bool(doc.no_activity):
            doc.evidence = ""
    else:
        doc = frappe.get_doc(
            dict(
                doctype=DT,
                record_key=digest(company, canteen, when, kind),
                company=company,
                canteen=canteen,
                kind=kind,
                service_date=when,
                reported_at=now_datetime(),
                history="[]",
            )
        )
    doc.details = json.dumps(detail, ensure_ascii=False)
    doc.reporter = frappe.session.user
    doc.exception = issue
    doc.no_activity = int(idle)
    doc.save(ignore_permissions=True)
    if picture:
        raw = alarm_input.normalized(diet_files.decode(picture, 5 * 1024 * 1024))
        f = save_file(
            "ledger-" + frappe.generate_hash(length=20) + ".jpg",
            raw,
            DT,
            doc.name,
            is_private=1,
        )
        c.require(
            f.is_private
            and f.attached_to_doctype == DT
            and f.attached_to_name == doc.name
            and f.file_url.startswith("/private/files/"),
            "凭证保存失败。",
        )
        doc.db_set("evidence", f.name)
    directory._event(
        "修订专项台账" if version else "填报专项台账", doc.name, kind, company
    )
    return doc.name
