"""Opening checklist for the school selected on the meal workspace."""
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import business_admin_scope
from tongjianyun.business_admin import can_manage
from tongjianyun.canteen_ops import common, credential_opening


def _first(doctype, filters, fields=("name",), order="modified desc", **kwargs):
    if frappe.has_permission(doctype, "read"):
        rows = frappe.get_list(doctype, filters=filters, fields=list(fields), order_by=order, limit_page_length=1, **kwargs)
        return next(iter(rows), None)


def _new(doctype, label, defaults):
    if frappe.has_permission(doctype, "create"):
        return dict(kind="opening-new", doctype=doctype, label=label, defaults=defaults)


def _open(doctype, row, label):
    return dict(kind="form", doctype=doctype, label=label, name=row.name)


def _step(title, status, detail, action=None, done=False, waiting_for=""):
    return dict(title=title, status=status, detail=detail, action=action, done=done, waiting_for=waiting_for)


def _suppliers(company, *, search=None, start=0, page_length=0):
    if not frappe.has_permission("Supplier", "read"):
        return []
    # Match the same four school affiliations as the Supplier permission hook, then apply Desk access.
    predicate = business_admin_scope._supplier("s.name", business_admin_scope._literal(company))
    candidates = frappe.db.sql(f"SELECT s.name FROM `tabSupplier` s WHERE s.disabled=0 AND {predicate}", pluck=True)
    if not candidates:
        return []
    filters = {"name": ["in", candidates], "disabled": 0}
    if search is None:
        return frappe.get_list("Supplier", filters=filters, pluck="name", order_by="name asc", limit_page_length=0)
    return frappe.get_list("Supplier", filters=filters, fields=["name", "supplier_name"], as_list=True,
                           or_filters={field: ["like", f"%{search}%"] for field in ("name", "supplier_name")},
                           order_by="supplier_name asc, name asc", limit_start=start, limit_page_length=page_length)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def school_supplier_query(doctype, txt, searchfield, start, page_len, filters):
    company = (frappe.parse_json(filters) or {}).get("company")
    if not company:
        return []
    common.permission(doctype == "Supplier" and can_manage(company))
    return _suppliers(company, search=txt or "", start=start, page_length=min(max(int(page_len), 1), 100))


def _term_project(site, scope, today, *, link_week=True):
    external = site and site.service_mode == "园外供餐"
    title = "建立学期膳食项目"
    if not site:
        return _step(title, "待建食堂", "食堂建档后即可安排学期供餐。", waiting_for="等食堂建档")
    filters = {**scope, "docstatus": ["<", 2], "to_date": [">=", today]}
    defaults = dict(scope)
    detail = "设置供餐日期和负责人，提交后生成每周任务。"
    if frappe.db.exists("DocType", "Academic Term"):
        period = _first("Academic Term", {"docstatus": ["<", 2], "term_end_date": [">=", today]},
                        ("term_name", "term_start_date", "term_end_date"), "term_start_date asc",
                        or_filters=[["company", "=", scope["company"]], ["company", "is", "not set"]])
        if period:
            first, last = period.term_start_date, period.term_end_date
            filters.update(from_date=["<=", last], to_date=[">=", max(getdate(today), getdate(first))])
            defaults.update(from_date=str(first), to_date=str(last), project_title=f"{period.term_name}膳食项目")
            detail = f"{period.term_name} · {first} 至 {last}，请确认供餐安排和负责人。"
    term = _first(common.TERM, filters, ("name", "docstatus", "project_title"), "docstatus desc, from_date asc")
    if not term:
        return _step(title, "待建项目", detail, _new(common.TERM, "创建学期膳食项目", defaults))
    if not term.docstatus:
        editable = frappe.has_permission(common.TERM, "write", doc=term.name)
        return _step("办理学期膳食项目草稿", "项目草稿", term.project_title,
                     _open(common.TERM, term, "继续填写" if editable else "查看草稿"),
                     waiting_for="" if editable else "等项目负责人提交")
    if not link_week:
        return _step(title, "项目已建立", term.project_title, _open(common.TERM, term, "查看学期项目"), True)
    kind = "供餐方菜单公示" if external else "编排周食谱"
    tasks = {**scope, "term_project": term.name, "docstatus": ["<", 2], "task_kind": kind}
    day = getdate(today)
    monday = day - timedelta(days=day.weekday())
    task = _first(common.TASK, {**tasks, "week_start": [">=", monday]}, order="week_start asc")
    action = _open(common.TASK, task, "打开供餐周任务") if task else _open(common.TERM, term, "查看学期项目")
    return _step("建立学期膳食项目", "项目已建立",
                 "可从供餐周任务进入菜单公示。" if external else "可从供餐周任务进入周食谱编排。", action, True)


def term_project_tasks(queue, site, opening_step=None):
    if not frappe.has_permission(common.TERM, "read"):
        return
    scope = {"company": site.company, "canteen": site.name}
    if frappe.has_permission(common.TERM, "create"):
        step = opening_step or _term_project(site, scope, queue.today, link_week=False)
        if step["action"] and step["action"]["kind"] == "opening-new":
            queue.add((common.TERM, site.name, "new"), step["title"], step["action"],
                      detail=step["detail"], priority=10)
    if not frappe.has_permission(common.TERM, "write"):
        return
    drafts = frappe.get_list(common.TERM, filters={**scope, "docstatus": 0, "to_date": [">=", queue.today]},
                             fields=["name", "project_title", "from_date", "to_date"], limit_page_length=0)
    for draft in drafts:
        if frappe.has_permission(common.TERM, "write", doc=draft.name):
            queue.add((common.TERM, draft.name), "办理学期膳食项目草稿", _open(common.TERM, draft, "继续填写"),
                      date=draft.from_date, detail=f"{draft.project_title} · {draft.from_date} 至 {draft.to_date}",
                      priority=10)


def _credential(site, suppliers, scope, today):
    title = "供应商资质"
    if not site or not suppliers:
        return _step(title, "待补资料", "为现有供应商登记证照和有效期。",
                     waiting_for="等食堂建档" if not site else "等供应商建档")
    filters = {**scope, "subject_kind": "供应商", "supplier": ["in", suppliers]}
    docs = frappe.get_list(common.CREDENTIAL, filters={**filters, "docstatus": ["<", 2]},
                           fields=["name", "supplier", "from_date", "to_date", "docstatus"],
                           order_by="modified desc", limit_page_length=0) if frappe.has_permission(common.CREDENTIAL, "read") else []
    verified = {r.supplier for r in docs if r.docstatus and str(r.from_date) <= today <= str(r.to_date)}
    missing = [s for s in suppliers if s not in verified]
    if not missing:
        current = next(r for r in docs if r.docstatus and str(r.from_date) <= today <= str(r.to_date))
        return _step(title, "已核对", f"{len(verified)} 家供应商有已提交且在有效期内的资质。",
                     _open(common.CREDENTIAL, current, "查看资质"), True)
    detail = f"{len(suppliers)} 家供应商中，{len(missing)} 家缺本食堂当前有效的资质。"
    draft = next((r for r in docs if not r.docstatus and r.supplier in missing), None)
    if draft:
        return _step(title, "资质草稿", detail, _open(common.CREDENTIAL, draft, "查看资质草稿"))
    return _step(title, "待补资质", detail,
                 _new(common.CREDENTIAL, "补充资质", {**scope, "subject_kind": "供应商", "supplier": missing[0]}))


def _policy(site, scope, today):
    title = "采购与结算规则"
    if not site:
        return _step(title, "待建食堂", "指定采购受理人和规则有效期。", waiting_for="等食堂建档")
    current = {**scope, "from_date": ["<=", today], "to_date": [">=", today]}
    active = _first(common.POLICY, {**current, "docstatus": 1})
    if active:
        return _step(title, "已生效", "当前日期已有生效规则。", _open(common.POLICY, active, "查看规则"), True)
    draft = _first(common.POLICY, {**scope, "docstatus": 0, "to_date": [">=", today]})
    if draft:
        return _step(title, "规则草稿", "已有规则草稿，可查看内容和提交进度。", _open(common.POLICY, draft, "查看规则草稿"))
    future = _first(common.POLICY, {**scope, "docstatus": 1, "from_date": [">", today]},
                    ("name", "from_date"), "from_date asc")
    if future:
        return _step(title, "待生效", f"已提交，将于 {future.from_date} 生效。",
                     _open(common.POLICY, future, "查看规则"), waiting_for="等规则生效")
    return _step(title, "待设置", "指定采购受理人、审核要求和规则有效期。",
                 _new(common.POLICY, "设置规则", scope))


def role_coverage(company, site=None):
    """Count explicit enabled school assignments, without returning account identities."""
    from tongjianyun import business_admin, business_roles as roles
    from tongjianyun.canteen_ops.service_flow import ROLE_DUTIES

    common.permission(can_manage(company))
    if not business_admin.is_business_admin():
        return []
    scope = frappe.get_all("User Permission", filters={
        "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1,
    }, pluck="user")
    members = set(frappe.get_all("User", filters={
        "name": ["in", scope], "enabled": 1, "user_type": "System User",
    }, pluck="name")) if scope else set()
    members.difference_update(("Administrator", "Guest"))
    if site and members:
        permitted = {}
        for limit in frappe.get_all("User Permission", filters={
                "user": ["in", list(members)], "allow": common.CANTEEN,
                "apply_to_all_doctypes": 1}, fields=["user", "for_value"]):
            permitted.setdefault(limit.user, set()).add(limit.for_value)
        members = {u for u in members if u not in permitted or site.name in permitted[u]}
    positions = [r for r in roles.SCHOOL_ROLES if r != roles.ADMIN]
    if site and site.service_mode == "园外供餐":
        positions = [r for r in positions if r not in (roles.KITCHEN, roles.STOCK)]
    assignments = {r: set() for r in positions}
    if members:
        for row in frappe.get_all("Has Role", filters={
            "parenttype": "User", "parent": ["in", list(members)], "role": ["in", positions],
        }, fields=["role", "parent"]):
            assignments[row.role].add(row.parent)
    return [dict(role=r, count=len(assignments[r]), duty=ROLE_DUTIES.get(r)) for r in positions]


def checklist(company, site, today, *, certificates=None):
    scope = {"company": company}
    if site:
        scope["canteen"] = site.name
    create = _new(common.CANTEEN, "建立食堂档案", {"company": company}) if not site else None
    suppliers = _suppliers(company)
    add = dict(kind="opening-supplier", company=company, label="添加供应商") if frappe.has_permission("Supplier", "create") else None
    if suppliers:
        action = dict(kind="form", doctype="Supplier", name=suppliers[0], label="查看") if len(suppliers) == 1 else dict(
            kind="list", doctype="Supplier", label="查看", filters={"name": ["in", suppliers]},
        )
        supplier = _step("建立供应商档案", "已建档",
                         suppliers[0] if len(suppliers) == 1 else f"本园已有 {len(suppliers)} 家可用供应商。",
                         action, True)
    else:
        supplier = _step("建立供应商档案", "待建档", "登记供货单位，后续可用于询价和配送。", add)
    relevant = [site.service_supplier] if site and site.service_mode == "园外供餐" and site.service_supplier in suppliers else suppliers
    inactive = _first(common.CANTEEN, {**scope, "disabled": 1}) if not site else None
    canteen = (
        _step("建立食堂档案", "已建档", site.canteen_name, _open(common.CANTEEN, site, "查看"), True)
        if site else _step("建立食堂档案", "待建档", "选择供餐方式，登记场所、仓库或供餐单位。", create)
    )
    return dict(create=create, canteen=canteen, inactive=_open(common.CANTEEN, inactive, "查看停用食堂") if inactive else None,
                menu=_term_project(site, scope, today), supplier=supplier,
                credential=_credential(site, relevant, scope, today), policy=_policy(site, scope, today),
                **credential_opening.steps(site, certificates))


@frappe.whitelist(methods=["POST"])
def create_supplier(company: str, supplier_name: str, supplier_type: str = "Company", supplier_group: str | None = None):
    common.permission(bool(company) and can_manage(company) and frappe.has_permission("Supplier", "create"))
    common.linked("Company", company)
    name = (supplier_name or "").strip()
    common.require(name, "请填写供应商名称。")
    doc = frappe.new_doc("Supplier")
    doc.supplier_name = name
    common.require(supplier_type in (doc.meta.get_field("supplier_type").options or "").splitlines(), "请选择有效的供应商类型。")
    doc.supplier_type = supplier_type
    if supplier_group:
        group = common.linked("Supplier Group", supplier_group)
        common.require(not group.is_group, "请选择具体的供应商分组。")
        doc.supplier_group = supplier_group
    doc.append("allowed_companies", {"company": company})
    doc.flags.tjy_opening_company = company
    doc.insert()
    return dict(name=doc.name, supplier_name=doc.supplier_name)
