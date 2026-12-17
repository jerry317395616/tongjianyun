"""Dedicated projections and explicit mutations for the regional supplier registry."""

import json
import re
import unicodedata

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import directory, vendor_scope as v, vendor_certificates as certs

PUBLIC = {"title", "kind", "group", *v.PROFILE_FIELDS}
AGREEMENT = {"company", "sites", "contract", "scope", "start", "end", "stage"}


def _groups():
    return frappe.get_all(
        "Supplier Group", filters={"is_group": 0}, pluck="name", order_by="name asc", limit_page_length=0
    )


def _card(reg, obj, day):
    doc = obj.doc
    return dict(
        id=doc.name,
        title=doc.supplier_name,
        kind=doc.supplier_type,
        group=doc.supplier_group,
        code=obj.profile.credit_code or "",
        categories=obj.profile.categories or "",
        disabled=bool(doc.disabled),
        schools=[dict(company=co, status=v.stage(obj.agreements.get(co), day)) for co in obj.visible],
    )


@frappe.whitelist(methods=["GET"])
def listing():
    reg = v.scope()
    day = getdate()
    items = v.partners(reg)
    can_create = any(s["add"] for s in reg.schools.values())
    return dict(
        today=str(day),
        admin=reg.admin,
        schools=list(reg.schools.values()),
        sites=list(reg.sites.values()),
        groups=_groups() if any(s["add"] or s["edit"] for s in reg.schools.values()) else [],
        types=v.TYPES,
        create=can_create,
        rows=[_card(reg, o, day) for o in items.values()],
        certificates=certs.cards(reg, items, day),
    )


def _safe_updates(reg, obj):
    if not obj.editable or reg.admin:
        return obj.editable
    # Historical trading ties outside the current school grants also block shared master edits.
    for dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice", "Supplier Quotation"):
        if frappe.db.exists(
            dt,
            dict(supplier=obj.doc.name, company=("not in", [k for k, s in reg.schools.items() if s["edit"]])),
        ):
            return False
    return True


@frappe.whitelist(methods=["GET"])
def detail(vendor):
    reg = v.scope()
    obj = v.partner(reg, vendor)
    day = getdate()
    logs = []
    if obj.visible:
        logs = frappe.get_all(
            directory.EVENT,
            filters=dict(
                target=vendor, company=v.board._inside(obj.visible), event_type=("like", "供应商·%")
            ),
            fields=["creation", "event_type", "company", "summary"] + (["operator"] if reg.admin else []),
            order_by="creation desc",
            limit_page_length=0,
        )
        if not reg.admin:
            logs = [
                r
                for r in logs
                if r.event_type != "供应商·查看证照原件"
                and ("证照" not in r.event_type or reg.schools[r.company]["cert"])
            ]
    return dict(
        **_card(reg, obj, day),
        profile={k: obj.profile.get(k) or "" for k in v.PROFILE_FIELDS},
        version=v.revision(obj),
        editable=_safe_updates(reg, obj),
        restricted=bool(obj.doc.restrict_to_companies),
        cooperation=v.relations(reg, obj, day),
        certificates=certs.cards(reg, {vendor: obj}, day),
        logs=logs,
    )


def _normalized(val):
    return "".join(unicodedata.normalize("NFKC", val or "").upper().split())


def _identity(data, ignore=None):
    require(isinstance(data, dict) and set(data) <= PUBLIC, "请核对供应商资料字段。")
    name = v.text(data.get("title"), 120, True)
    kind = v.text(data.get("kind"), 40, True)
    group = v.text(data.get("group", ""), 140)
    require(kind in v.TYPES and (not group or group in _groups()), "请选择有效类型和明细分组。")
    fields = {
        k: v.text(data.get(k, ""), 300 if k in ("address", "categories") else 120) for k in v.PROFILE_FIELDS
    }
    code = fields["credit_code"] = _normalized(fields["credit_code"])
    require(not code or re.fullmatch(r"[A-Z0-9]{18}", code), "统一社会信用代码须为 18 位字母或数字。")
    require(
        not fields["phone"] or re.fullmatch(r"[+0-9()（） #\-]{5,36}", fields["phone"]), "请核对联系电话。"
    )
    # Match against the entire site but do not disclose names or school associations outside the caller's area.
    collision = "企业名称或信用代码已登记，请核对现有档案或联系管理员关联学校。"
    for supplier in v.board._rows("Supplier", {}, "name supplier_name tax_id"):
        if supplier.name != ignore:
            require(
                _normalized(name) not in (_normalized(supplier.supplier_name), _normalized(supplier.name))
                and not (code and _normalized(supplier.tax_id) == code),
                collision,
            )
    if code:
        require(
            not frappe.db.exists(v.PROFILE, {"credit_code": code, "supplier": ("!=", ignore or "")}),
            collision,
        )
    return dict(supplier_name=name, supplier_type=kind, supplier_group=group or None), fields


def _profile(name, fields, old=None):
    doc = frappe.get_doc(v.PROFILE, old.name, for_update=True) if old else frappe.new_doc(v.PROFILE)
    doc.supplier = name
    doc.update(fields)
    doc.save(ignore_permissions=True)


def _cooperation(reg, data):
    require(isinstance(data, dict) and set(data) <= AGREEMENT, "请核对合作资料。")
    co = v.text(data.get("company"), 140, True)
    location = data.get("sites", [])
    require(
        isinstance(location, list)
        and all(
            isinstance(k, str)
            and k in reg.sites
            and reg.sites[k]["company"] == co
            and not reg.sites[k]["disabled"]
            for k in location
        ),
        "请选择本校启用的食堂。",
    )
    selected = json.dumps(sorted(set(location)), ensure_ascii=False)
    require(len(selected.encode()) < 64000, "食堂数量超出限制。")
    stage = data.get("stage")
    require(stage in ("合作中", "已暂停", "已终止"), "请选择合作状态。")
    start, end = v.period(data.get("start"), data.get("end"))
    return dict(
        company=co,
        sites=selected,
        stage=stage,
        starts_on=start,
        ends_on=end,
        contract_no=v.text(data.get("contract", "")),
        supply_scope=v.text(data.get("scope", ""), 400),
    )


def _record(name, fields, old=None):
    doc = frappe.get_doc(v.COOP, old.name, for_update=True) if old else frappe.new_doc(v.COOP)
    doc.supplier = name
    doc.relation_id = v.token(name, fields["company"])
    doc.update(fields)
    doc.save(ignore_permissions=True)


def _locked_partner(reg, name):
    obj = v.partner(reg, name)
    stored = frappe.db.get_value(
        "Supplier", name, ["modified", "restrict_to_companies"], as_dict=True, for_update=True
    )
    require(
        stored
        and str(stored.modified) == str(obj.doc.modified)
        and stored.restrict_to_companies == obj.doc.restrict_to_companies,
        "供应商资料已更新，请刷新。",
    )
    return obj


def _version(obj, version):
    require(version == v.revision(obj), "企业资料或关联范围有变，请刷新。")


@frappe.whitelist(methods=["POST"])
def create(info, cooperation):
    directory._locked()
    reg = v.scope()
    link = directory._object(cooperation)
    v.authorized(reg, link.get("company"), "add")
    fields = _cooperation(reg, link)
    native, profile = _identity(directory._object(info))
    doc = frappe.new_doc("Supplier")
    doc.update(native)
    doc.restrict_to_companies = 1
    doc.append("allowed_companies", dict(company=fields["company"]))
    doc.insert(ignore_permissions=True)
    require(
        doc.restrict_to_companies and [a.company for a in doc.allowed_companies] == [fields["company"]],
        "学校范围保存失败。",
    )
    _profile(doc.name, profile)
    _record(doc.name, fields)
    directory._event("供应商·新建档案", doc.name, "登记企业及合作学校", fields["company"])
    return doc.name


@frappe.whitelist(methods=["POST"])
def edit(vendor, version, info):
    directory._locked()
    reg = v.scope()
    obj = _locked_partner(reg, vendor)
    permission(_safe_updates(reg, obj), "共享供应商须由覆盖全部关联学校的管理员修改。")
    _version(obj, version)
    values = dict(
        title=obj.doc.supplier_name,
        kind=obj.doc.supplier_type,
        group=obj.doc.supplier_group or "",
        **{k: obj.profile.get(k) or "" for k in v.PROFILE_FIELDS},
    )
    values.update(directory._object(info))
    native, profile = _identity(values, vendor)
    changes = {k: val for k, val in native.items() if (obj.doc.get(k) or None) != val}
    extra = [k for k, val in profile.items() if (obj.profile.get(k) or "") != val]
    require(changes or extra, "未修改任何资料。")
    # Preserve the ERP key, tax data, accounting and portal rows. A full save also syncs portal users.
    if changes:
        # set_value adds modification metadata to its input. Keep the audit field list business-only.
        frappe.db.set_value("Supplier", vendor, changes.copy())
        frappe.clear_document_cache("Supplier", vendor)
    if extra:
        _profile(vendor, profile, obj.profile)
    labels = dict(
        supplier_name="名称",
        supplier_type="类型",
        supplier_group="分组",
        credit_code="信用代码",
        legal_person="法人",
        contact_name="联系人",
        phone="电话",
        address="地址",
        categories="供应类别",
    )
    for co in obj.visible or [""]:
        directory._event("供应商·更新档案", vendor, "、".join(labels[k] for k in [*changes, *extra]), co)
    return vendor


@frappe.whitelist(methods=["POST"])
def cooperate(vendor, version, cooperation, mode):
    directory._locked()
    reg = v.scope()
    data = directory._object(cooperation)
    co = data.get("company")
    require(mode in ("link", "update"), "请选择合作操作。")
    v.authorized(reg, co, "add" if mode == "link" else "edit")
    obj = _locked_partner(reg, vendor)
    fields = _cooperation(reg, data)
    if mode == "link":
        permission(_safe_updates(reg, obj) and not obj.doc.disabled)
        _version(obj, version)
        require(co not in obj.companies, "已关联该学校，请刷新。")
        if obj.doc.restrict_to_companies:
            # Only append the chosen school. Never drop existing restrictions or touch portal permissions.
            doc = frappe.get_doc("Supplier", vendor, for_update=True)
            require(
                doc.restrict_to_companies and co not in {r.company for r in doc.allowed_companies},
                "请重新核对已关联学校。",
            )
            row = doc.append("allowed_companies", dict(company=co))
            row.db_insert()
            frappe.db.set_value("Supplier", vendor, "restrict_to_companies", 1)
            frappe.clear_document_cache("Supplier", vendor)
    else:
        permission(co in obj.visible)
        require(version == v.relation_version(obj, co), "合作资料已被修改，请刷新。")
    _record(vendor, fields, obj.agreements.get(co))
    directory._event(
        "供应商·关联学校" if mode == "link" else "供应商·更新合作",
        vendor,
        fields["stage"]
        + " · "
        + str(fields["starts_on"] or "未定")
        + " 至 "
        + str(fields["ends_on"] or "未定"),
        co,
    )
    return vendor
