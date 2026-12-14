"""Desk API for school-specific family menu publication. Never publish from a GET request."""
from collections import Counter
import hashlib
import json
import secrets

import frappe
from frappe.utils import getdate, now, today

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c, meal_operations as ops, publication_data as data
from tongjianyun.canteen_ops.family_menu import _qr, pending_publication
from tongjianyun.canteen_ops.service_flow import monday_of, site_for_user


def _access():
    c.permission(frappe.has_permission(ops.PUBLIC, "read") and not c.restricted_supplier())


def _manager():
    return bool(c.roles().intersection({roles.ADMIN, "System Manager"}))


def _can_withdraw(doc):
    return doc.docstatus == 1 and (doc.has_permission("cancel") or (
        roles.DIRECTOR in c.roles() and doc.has_permission("submit") and doc.has_permission("write")))


def _settings(site):
    row = data.channel(site.name)
    c.permission(not row or row.company == site.company)
    result = dict(mode=row.access_mode or "关闭", version=str(row.modified or ""), **data.defaults(site))
    if _manager():
        result.update(key=row.url_key or "", log=json.loads(row.audit or "[]")[-8:][::-1])
    return result


@frappe.whitelist(methods=["GET"])
def settings(canteen: str):
    _access()
    c.permission(_manager())
    return _settings(site_for_user(canteen))


def _info(values):
    c.require(isinstance(values, dict) and set(values) <= set(data.INFO), "请核对公开字段。")
    for k in data.INFO:
        value = values.get(k, "")
        c.require(isinstance(value, str) and len(value) <= (140 if k == "operator_name" else 2000), "请核对公示说明长度。")
    return {k: values.get(k, "").strip() for k in data.INFO}


@frappe.whitelist(methods=["POST"])
def configure(canteen: str, version: str, mode: str, info, rotate: int = 0):
    _access()
    c.permission(_manager())
    site = site_for_user(canteen)
    c.require(mode in data.MODES, "请选择公示范围。")
    c.lock_company(site.company)
    old = data.channel(site.name, lock=True)
    c.permission(not old or old.company == site.company)
    c.require(str(old.modified or "") == version, "公示设置已更新，请重新打开。")
    values = _info(frappe.parse_json(info))
    key = (old.url_key if not rotate else None) or secrets.token_urlsafe(36)
    log = json.loads(old.audit or "[]")
    log.append(dict(at=now()[:16], user=frappe.session.user, mode=mode, rotated=bool(rotate)))
    fields = dict(access_mode=mode, url_key=key if mode != "关闭" else None, audit=frappe.as_json(log), **values)
    if old:
        frappe.db.set_value(data.CHANNEL, site.name, fields)
    else:
        frappe.get_doc(dict(doctype=data.CHANNEL, canteen=site.name, company=site.company,
                            **fields)).insert(ignore_permissions=True)
    return _settings(site)


@frappe.whitelist(methods=["GET"])
def fixed_qr(canteen: str):
    row = settings(canteen)
    c.require(row["key"] and row["mode"] != "关闭", "固定二维码尚未启用。")
    return _qr(row["key"], "canteen-menu.png")


def _summary(row, editions, feedback, labels):
    ed = editions.get(row.name, frappe._dict())
    status = ("已撤回" if row.docstatus == 2 else "草稿" if not row.docstatus
              else "已变更" if (row.public_revision or 0) > 1 else "已公示")
    return dict(name=row.name, status=status, week=str(row.week_start), meal_week=row.meal_week,
                canteen=row.canteen, site=labels.get(row.canteen, row.canteen),
                company=row.company, operator=row.operator_name, version=row.public_revision or 0,
                at=str(ed.published_at or "")[:16], views=ed.views or 0, feedback=feedback[row.name])


@frappe.whitelist(methods=["GET"])
def board():
    _access()
    sites = c.records(c.CANTEEN, {"disabled": 0}, ["name", "company", "canteen_name", "service_mode"])
    sites = [s for s in sites if ops.permitted(frappe.get_doc(dict(doctype=ops.PUBLIC, canteen=s.name, company=s.company)))]
    labels = {s.name: s.canteen_name for s in sites}
    fields = ["name", "company", "canteen", "week_start", "meal_week", "operator_name", "docstatus", "public_revision"]
    rows = c.records(ops.PUBLIC, {"canteen": ["in", list(labels)]}, fields) if sites else []
    rows = [r for r in rows if frappe.has_permission(ops.PUBLIC, "read", doc=r.name)]
    ids = [r.name for r in rows]
    editions = {e.name: e for e in frappe.get_all(data.EDITION, {"name": ["in", ids]},
                ["name", "published_at", "views"])} if ids else {}
    feedback = Counter()
    can_feedback = bool(frappe.has_permission(ops.OPINION, "read"))
    if ids and can_feedback:
        feedback.update(x.publication for x in c.records(ops.OPINION, {"publication": ["in", ids],
                        "docstatus": ["<", 2]}, ["publication"]))
    items = [_summary(r, editions, feedback, labels) for r in rows]
    if ids and frappe.has_permission(c.WEEK, "read"):
        week_ids = list({r.meal_week for r in rows if r.meal_week})
        titles = {w.name: w.title for w in c.records(c.WEEK, {"name": ["in", week_ids]},
                  ["name", "title"]) if frappe.has_permission(c.WEEK, "read", doc=w.name)} if week_ids else {}
        for item in items:
            item["title"] = titles.get(item["meal_week"])
    existing = {(r.canteen, str(r.week_start)) for r in rows if r.docstatus != 2}
    create = bool(frappe.has_permission(ops.PUBLIC, "create"))
    if (create or _manager()) and labels and frappe.has_permission(c.WEEK, "read"):
        weeks = c.records(c.WEEK, {"custom_tjy_canteen": ["in", list(labels)], "docstatus": 1},
                          ["name", "company", "week_start", "custom_tjy_canteen", "title"])
        for week in weeks:
            site = week.custom_tjy_canteen
            if ((site, str(week.week_start)) in existing or not frappe.has_permission(c.WEEK, "read", doc=week.name)):
                continue
            items.append(dict(name="", status="待公示", canteen=site, site=labels[site], operator="",
                              week=str(week.week_start), company=week.company, meal_week=week.name,
                              title=week.title, at="", views=0, feedback=0, version=0))
    items.sort(key=lambda r: (r["week"], r["status"] != "已撤回", r["at"]), reverse=True)
    return dict(items=items, sites=sites, create=create, manager=_manager(), can_feedback=can_feedback,
                monday=str(monday_of(today())))


def _get(name, meal_week, lock=False):
    _access()
    if name:
        doc = c.linked(ops.PUBLIC, name, lock=lock)
        c.permission(ops.permitted(doc))
        site = site_for_user(doc.canteen)
    else:
        week = c.submitted(c.linked(c.WEEK, meal_week, lock=lock))
        site = site_for_user(week.custom_tjy_canteen)
        c.require(site.service_mode != "园外供餐" and week.company == site.company, "请核对供餐食堂。")
        if _manager() and not frappe.has_permission(ops.PUBLIC, "create"):
            scope = dict(company=site.company, canteen=site.name, week_start=str(week.week_start))
            c.require(not frappe.db.exists(ops.PUBLIC, dict(scope, docstatus=["<", 2])), "请刷新并查看已有公示。")
            defaults = dict(**scope, meal_week=week.name)
        else:
            action = pending_publication(site, week.week_start, week.name)
            c.require(action and action.get("kind") == "new", "请刷新列表，核对是否已有公示或缺少新建权限。")
            defaults = action["defaults"]
        doc = frappe.new_doc(ops.PUBLIC)
        doc.update({**defaults, **data.defaults(site)})
        c.permission(ops.permitted(doc))
    c.permission(doc.company == site.company and site.name == doc.canteen)
    return doc, site


def _digest(doc, lines, extras):
    payload = [doc.meal_week, str(doc.week_start), lines, extras]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _supplier_names(doc):
    # An optional hint for staff. Never copy supplier identities into the public page automatically.
    if not doc.meal_week or not frappe.has_permission("Purchase Order", "read"):
        return []
    orders = c.records("Purchase Order", {"company": doc.company, "custom_meal_week": doc.meal_week,
                       "docstatus": 1}, ["name", "supplier_name"])
    return sorted({r.supplier_name for r in orders if r.supplier_name and
                   frappe.has_permission("Purchase Order", "read", doc=r.name)})


@frappe.whitelist(methods=["GET"])
def detail(name: str = "", meal_week: str = ""):
    doc, site = _get(name, meal_week)
    draft = not doc.docstatus
    edition = data.get_edition(doc.name) if doc.name else frappe._dict()
    lines = ops.menu_lines(doc) if draft else json.loads(doc.public_menu or "[]")
    extra = data.additions(doc) if draft else json.loads(edition.extras or "{}")
    feedback = []
    if doc.name and frappe.has_permission(ops.OPINION, "read"):
        feedback = [r for r in c.records(ops.OPINION, {"publication": doc.name, "docstatus": ["<", 2]},
                    ["name", "docstatus", "opinion", "category", "menu_detail", "service_date", "reply"])
                    if frappe.has_permission(ops.OPINION, "read", doc=r.name)]
    writable = draft and doc.has_permission("create" if doc.is_new() else "write")
    return dict(name=doc.name or "", meal_week=doc.meal_week, start=str(doc.week_start), company=doc.company,
                canteen=doc.canteen, site=site.canteen_name, state=doc.docstatus, version=str(doc.modified or ""),
                meals=lines, extras=extra, digest=_digest(doc, lines, extra), today=today(),
                operator=doc.operator_name, origins=doc.origins, additives=doc.additives,
                history=json.loads(edition.history or "[]"), withdrawal=edition.withdrawal,
                key=doc.public_key if doc.docstatus == 1 else "", revision=doc.public_revision,
                change_notice=doc.change_notice, feedback=feedback, editable=bool(writable),
                suppliers=_supplier_names(doc) if writable else [],
                can_publish=bool(writable and doc.has_permission("submit")), can_withdraw=bool(_can_withdraw(doc)))


@frappe.whitelist(methods=["POST"])
def save(info, digest: str, name: str = "", meal_week: str = "", version: str = "", publish: int = 0):
    if not name:
        c.permission(frappe.has_permission(ops.PUBLIC, "create"))
    doc, site = _get(name, meal_week)
    c.lock_company(site.company)
    doc, site = _get(name, meal_week, lock=True)
    c.require(doc.docstatus == 0 and str(doc.modified or "") == version, "公示已更新，请重新核对。")
    doc.check_permission("create" if doc.is_new() else "write")
    doc.update(_info(frappe.parse_json(info)))
    if publish:
        doc.check_permission("submit")
        c.require(digest == _digest(doc, ops.menu_lines(doc), data.additions(doc)), "菜单已变更，请刷新并重新核对。")
    if doc.is_new():
        doc.insert()
    else:
        doc.save()
    if publish:
        doc.submit()
    return doc.name


@frappe.whitelist(methods=["POST"])
def withdraw(name: str, version: str, reason: str):
    doc, site = _get(name, "")
    c.lock_company(site.company)
    doc, site = _get(name, "", lock=True)
    c.permission(_can_withdraw(doc))
    c.require(str(doc.modified) == version and 0 < len(reason.strip()) <= 500, "请刷新状态并填写撤回原因。")
    # Delegation is limited to a submitted, readable publication in this school.
    if not doc.has_permission("cancel"):
        doc.flags.ignore_permissions = True
    doc.cancel()
    data.save_edition(doc, withdrawal=reason.strip())
    return doc.name


@frappe.whitelist(methods=["GET"])
def shared(canteen: str, week: str):
    """A published-only link for class staff and safety checks, independent of Desk write permissions."""
    from tongjianyun.canteen_ops import class_desk
    day = getdate(week)
    c.permission(not c.restricted_supplier() and bool(c.roles() & {roles.TEACHER, roles.SAFETY}))
    if class_desk.enabled():
        site = class_desk.site_for_user(canteen)
        c.permission(class_desk.classes(site, day))
    else:
        site = site_for_user(canteen)
    name = frappe.db.get_value(ops.PUBLIC, dict(company=site.company, canteen=canteen,
                               week_start=monday_of(day), docstatus=1))
    if not name:
        return {}
    doc = frappe.get_doc(ops.PUBLIC, name)
    if doc.meal_week and frappe.db.get_value(c.WEEK, doc.meal_week, "docstatus") != 1:
        return {}
    return dict(key=doc.public_key, site=site.canteen_name, start=str(doc.week_start))
