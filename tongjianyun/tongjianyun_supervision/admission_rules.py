"""Effective decisions for one school. No account, Supplier or order is modified by a ruling."""

from collections import defaultdict
from datetime import timedelta
import json

import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
    vendor_scope as vendors,
    vendor_certificates as certs,
)

POLICY = "Tongjianyun Admission Policy"
CASE = "Tongjianyun Admission Case"
MODES = ("区域审批", "学校审批", "两级审批")
PENDING = ("待学校审核", "待区域审核")
ISSUE = ("准入", "续期")
SPECIAL = ("列入黑名单", "解除黑名单", "存量履约")
LIMIT = ("已暂停", "已清退", "已过期", "未生效", "黑名单")
FIELDS = "name company supplier modified creation owner operation review_mode origin stage starts_on ends_on purchase_order supply_scope reason file_kind prechecker prechecked_at first_note reviewer decided_at decision_note basis"


def policies(companies):
    if not companies or not frappe.db.table_exists(POLICY):
        return {}
    return {
        r.company: r
        for r in board._rows(
            POLICY,
            dict(company=board._inside(companies)),
            "name modified company review_mode enforced school_enabled portal_enabled",
        )
        if r.company in companies
    }


def cases(companies, suppliers):
    result = defaultdict(list)
    if companies and suppliers and frappe.db.table_exists(CASE):
        for r in board._rows(
            CASE, dict(company=board._inside(companies), supplier=board._inside(suppliers)), FIELDS
        ):
            if r.company in companies and r.supplier in suppliers:
                result[r.company, r.supplier].append(r)
    return result


def state(rows, day):
    """Replay final decisions. A suspension cancels outstanding exceptions, removal never reinstates a vendor."""
    grant = pending = None
    restriction = ""
    orders = {}
    for row in sorted(rows, key=lambda r: (str(r.decided_at or r.creation), r.name)):
        if row.stage in PENDING:
            pending = row
        if row.stage != "已通过":
            continue
        op = row.operation
        if op == "存量履约":
            if getdate(row.starts_on) <= day <= getdate(row.ends_on):
                orders[row.purchase_order] = row
            continue
        orders.clear()
        if op in ISSUE:
            grant = row
            restriction = ""
        elif op == "恢复":
            restriction = ""
        elif op == "暂停":
            restriction = "已暂停"
        elif op == "列入黑名单":
            restriction = "黑名单"
        elif op in ("清退", "解除黑名单"):
            grant = None
            restriction = "已清退"
    status = restriction or "待补充准入"
    if grant and not restriction:
        end = getdate(grant.ends_on)
        if day < getdate(grant.starts_on):
            status = "未生效"
        elif day > end:
            status = "已过期"
        elif day + timedelta(days=30) >= end:
            status = "即将到期"
        else:
            status = "已准入"
    return frappe._dict(status=status, grant=grant, pending=pending, orders=orders)


def evidence(companies, suppliers):
    result = defaultdict(list)
    if not companies or not suppliers:
        return result
    rows = board._rows(
        c.CREDENTIAL,
        dict(
            company=board._inside(companies),
            supplier=board._inside(suppliers),
            subject_kind="供应商",
            docstatus=1,
        ),
        certs.FIELDS,
    )
    files = certs._files(rows)
    sites = {
        r.name: r.company
        for r in board._rows(c.CANTEEN, dict(company=board._inside(companies), disabled=0), "name company")
    }
    for r in rows:
        if (
            r.company in companies
            and r.supplier in suppliers
            and sites.get(r.canteen) == r.company
            and r.name in files
        ):
            result[r.company, r.supplier].append(r)
    return result


def qualified(records, day, site=None, agreement=None):
    allowed = json.loads(agreement.sites or "[]") if agreement else []
    return any(
        (not site or site == r.canteen)
        and (not allowed or r.canteen in allowed)
        and r.from_date
        and r.to_date
        and getdate(r.from_date) <= day <= getdate(r.to_date)
        for r in records
    )


class Gate:
    """Prefetch once for batches and for meal costing; evaluate at both action date and pricing date."""

    def __init__(self, company, suppliers):
        self.co = company
        policy = policies([company]).get(company)
        self.strict = bool(policy and policy.enforced)
        self.rows = cases([company], suppliers)
        targets = set(suppliers) if self.strict else {v for _, v in self.rows}
        self.qualifications = evidence([company], targets)
        self.agreements = {}
        if targets:
            self.agreements = {
                r.supplier: r
                for r in board._rows(
                    vendors.COOP,
                    dict(company=company, supplier=board._inside(targets)),
                    "supplier sites stage starts_on ends_on",
                )
            }

    def reason(self, vendor, day, site=None, order=None):
        result = state(self.rows.get((self.co, vendor), ()), day)
        if result.status == "黑名单":
            return "黑名单"
        if order and order in result.orders:
            return ""
        if result.status in LIMIT or (self.strict and not result.grant):
            return result.status
        if not result.grant:
            return ""
        agreement = self.agreements.get(vendor)
        if agreement and vendors.stage(agreement, day) != "合作中":
            return "合作关系无效"
        if not qualified(self.qualifications.get((self.co, vendor), ()), day, site, agreement):
            return "缺少有效资质原件或超出合作食堂范围"
        return ""


def unavailable(company, suppliers, site=None, on=None):
    """Filter recommendations without recording a blocked transaction or changing the historical offer."""
    names = {s for s in suppliers if s}
    if not company or not names:
        return {}
    gate = Gate(company, names)
    days = sorted({getdate(), getdate(on)})
    result = {}
    for vendor in names:
        for day in days:
            reason = gate.reason(vendor, day, site)
            if reason:
                result[vendor] = reason
                break
    return result


def check(company, suppliers, site=None, order=None, on=None):
    suppliers = {s for s in suppliers if s}
    if not company or not suppliers or not frappe.db.table_exists(CASE):
        return
    gate = Gate(company, suppliers)
    for vendor in sorted(suppliers):
        for day in sorted({getdate(), getdate(on)}):
            reason = gate.reason(vendor, day, site, order)
            if reason:
                if reason == "黑名单":
                    entry = max(
                        (
                            r
                            for r in gate.rows[company, vendor]
                            if r.operation == "列入黑名单" and r.stage == "已通过"
                        ),
                        key=lambda r: r.decided_at,
                    )
                    frappe.log_error(
                        title="供应商黑名单拦截",
                        reference_doctype=CASE,
                        reference_name=entry.name,
                        message=f"{company} · {vendor} · {site or ''} · {order or ''}",
                        defer_insert=True,
                    )
                c.require(
                    False, f"供应商「{frappe.utils.escape_html(vendor)}」{reason}，请在供应商准入管理中核对。"
                )


def sites_for(doc):
    requests = {r.material_request for r in doc.items if r.get("material_request")}
    sites = set()
    if requests:
        sites.update(
            frappe.get_all(
                c.DISPATCH,
                filters=dict(company=doc.company, docstatus=1, material_request=board._inside(requests)),
                pluck="canteen",
            )
        )
    week = doc.get("custom_meal_week")
    if not week and doc.get("custom_tjy_source_order"):
        week = frappe.db.get_value(
            "Purchase Order", dict(name=doc.custom_tjy_source_order, company=doc.company), "custom_meal_week"
        )
    if week:
        sites.add(frappe.db.get_value(c.WEEK, dict(name=week, company=doc.company), "custom_tjy_canteen"))
    return sites


def rfq(doc, suppliers=None):
    for site in sites_for(doc):
        check(
            doc.company,
            suppliers if suppliers is not None else [s.supplier for s in doc.suppliers],
            site,
            on=doc.transaction_date,
        )


def purchase(doc, method=None):
    if doc.supplier:
        for site in sites_for(doc):
            check(doc.company, [doc.supplier], site, on=doc.transaction_date)


def quotation(doc, method=None):
    for key in {i.request_for_quotation for i in doc.items if i.get("request_for_quotation")}:
        source = frappe.get_doc("Request for Quotation", key)
        rfq(source, [doc.supplier])
