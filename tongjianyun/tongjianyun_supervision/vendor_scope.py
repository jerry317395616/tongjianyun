"""School boundaries for shared native suppliers and school-specific cooperation records."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
import json

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import directory, regional_board as board

PROFILE = "Tongjianyun Vendor Profile"
COOP = "Tongjianyun Vendor Cooperation"
PROFILE_FIELDS = ("credit_code", "legal_person", "contact_name", "phone", "address", "categories")
TYPES = {"Company": "企业", "Individual": "个人", "Partnership": "合伙企业"}


def text(value, length=120, required=False):
    require(
        isinstance(value, str) and len(value) <= length and not any(x in value for x in "<>\r\n\x00"),
        "请核对内容、长度和特殊字符。",
    )
    value = value.strip()
    require(not required or value, "请填写所有必填项。")
    return value


def period(start, end, required=False):
    try:
        first, last = (date.fromisoformat(v) if required or v else None for v in (start, end))
    except (TypeError, ValueError):
        frappe.throw("请核对起止日期。")
    require(not first or not last or first <= last, "结束日期不能早于开始日期。")
    return first, last


def scope():
    role, allowed = board._scope()
    admin = role in directory.ADMIN
    rows, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"],
            title=r["school_name"],
            area=r["area_label"],
            rates="rates" in r["rights"],
            add="vendor_add" in r["rights"],
            edit="vendor_edit" in r["rights"],
            cert="vendor_cert" in r["rights"],
            proof="vendor_proof" in r["rights"],
            register="vendor_cert_edit" in r["rights"],
        )
        for r in rows
        if r["company"] and not r["disabled"] and "vendors" in r["rights"]
    }
    permission(admin or schools, "请联系管理员逐校开通供应商档案查看权限。")
    sites = (
        {
            r.name: dict(id=r.name, title=r.canteen_name or r.name, company=r.company, disabled=r.disabled)
            for r in board._rows(
                c.CANTEEN, dict(company=board._inside(schools)), "name company canteen_name disabled"
            )
            if r.company in schools
        }
        if schools
        else {}
    )
    return frappe._dict(schools=schools, sites=sites, admin=admin)


def authorized(reg, co, right):
    permission(isinstance(co, str) and co in reg.schools and reg.schools[co][right])


def affiliations(ids=None):
    # Membership for writing is checked against ALL schools, including those not in the caller's view.
    links = defaultdict(set)
    for dt, field, filters in [
        ("Company Restriction", "parent", dict(parenttype="Supplier", parentfield="allowed_companies")),
        ("Party Account", "parent", dict(parenttype="Supplier", parentfield="accounts")),
        ("Allowed To Transact With", "parent", dict(parenttype="Supplier", parentfield="companies")),
        (c.CREDENTIAL, "supplier", dict(subject_kind="供应商", docstatus=("<", 2))),
        (c.CANTEEN, "service_supplier", {}),
        (COOP, "supplier", {}),
    ]:
        filters[field] = board._inside(ids) if ids else ("is", "set")
        for row in board._rows(dt, filters, field + " company"):
            if row.get(field) and row.company:
                links[row.get(field)].add(row.company)
    return links


def manageable(reg, companies, restricted):
    if reg.admin:
        return True
    return bool(restricted and companies and all(reg.schools.get(k, {}).get("edit") for k in companies))


def token(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()


def partners(reg, vendor=None):
    if vendor is not None:
        permission(isinstance(vendor, str) and 0 < len(vendor) <= 140)
    membership = affiliations([vendor] if vendor else None)
    filters = {"is_internal_supplier": 0}
    if not reg.admin:
        visible = {key for key, cos in membership.items() if cos.intersection(reg.schools)}
        if not visible:
            return {}
        filters["name"] = board._inside(visible)
    if vendor:
        filters["name"] = vendor
    docs = board._rows(
        "Supplier",
        filters,
        "name supplier_name supplier_group supplier_type disabled restrict_to_companies represents_company modified",
    )
    result = {}
    for doc in docs:
        if doc.represents_company or (vendor and doc.name != vendor):
            continue
        companies = membership[doc.name]
        visible = sorted(companies.intersection(reg.schools))
        if not visible and not reg.admin:
            continue
        result[doc.name] = frappe._dict(
            doc=doc,
            companies=companies,
            visible=visible,
            editable=manageable(reg, companies, doc.restrict_to_companies),
            profile=frappe._dict(),
            agreements={},
        )
    if result:
        names = board._inside(result)
        for p in board._rows(
            PROFILE, dict(supplier=names), "name modified supplier " + " ".join(PROFILE_FIELDS)
        ):
            result[p.supplier].profile = p
        if reg.schools:
            for a in board._rows(
                COOP,
                dict(supplier=names, company=board._inside(reg.schools)),
                "name modified supplier company sites supply_scope contract_no starts_on ends_on stage",
            ):
                if a.company in result[a.supplier].visible:
                    result[a.supplier].agreements[a.company] = a
    return result


def partner(reg, vendor):
    permission(isinstance(vendor, str) and vendor)
    obj = partners(reg, vendor).get(vendor)
    permission(obj, "此供应商不在可查看范围内。")
    return obj


def revision(obj):
    return token(obj.doc.modified, obj.profile.modified, sorted(obj.companies))


def relation_version(obj, co):
    return token(obj.doc.name, co, obj.agreements[co].modified if co in obj.agreements else None)


def stage(agreement, day):
    if not agreement:
        return "已关联"
    if agreement.stage != "合作中":
        return agreement.stage
    if agreement.ends_on and getdate(agreement.ends_on) < day:
        return "已到期"
    if agreement.starts_on and getdate(agreement.starts_on) > day:
        return "未开始"
    return "合作中"


def relations(reg, obj, day):
    result = []
    for co in obj.visible:
        a = obj.agreements.get(co) or frappe._dict()
        ids = json.loads(a.sites or "[]")
        valid = [k for k in ids if reg.sites.get(k, {}).get("company") == co]
        result.append(
            dict(
                company=co,
                school=reg.schools[co]["title"],
                sites=valid,
                invalid=len(valid) != len(ids),
                scope=a.supply_scope or "",
                contract=a.contract_no or "",
                start=str(a.starts_on or ""),
                end=str(a.ends_on or ""),
                status=stage(a, day),
                stage=a.stage or "",
                version=relation_version(obj, co),
                editable=reg.schools[co]["edit"],
            )
        )
    return result
