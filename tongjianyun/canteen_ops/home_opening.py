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
    active = _first(common.POLICY, {**current, "docstatus": 1}, ("name", "cost_center", "finance_reviewer", "company", "canteen"))
    if active and active.get("finance_reviewer"):
        from tongjianyun.canteen_ops import reviewers
        error = reviewers.issue(active)
        if error or reviewers.conflicts(active, active.finance_reviewer):
            return _step(title, "审核人待核对", error or "财务审核人与未提交单据的制单人相同。",
                         _open(common.POLICY, active, "更正财务审核人"), waiting_for="童健云管理员")
    if active and not active.get("cost_center"):
        return _step(title, "待补成本中心", "采购规则已生效，开票前请由财务负责人核对食堂成本归属。",
                     _open(common.POLICY, active, "补齐成本中心"), waiting_for="财务负责人")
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
    positions = [r for r in roles.CORE_ROLES]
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


@frappe.whitelist(methods=["GET"])
def inspection(company, canteen=None):
    """On-demand preflight for the selected school. Keep it off the first dashboard request."""
    from tongjianyun import business_admin
    common.permission(bool(company) and business_admin.is_business_admin() and can_manage(company))
    common.permission(not common.allowed_values(common.CANTEEN))
    common.linked("Company", company)
    site = common.linked(common.CANTEEN, canteen) if canteen else None
    common.permission(not site or (not site.disabled and site.company == company))
    from tongjianyun.canteen_ops.quote_channels import portal_suppliers

    day = str(getdate())
    steps = []

    def check(label, dt, filters, ok, missing):
        if not frappe.db.exists("DocType", dt, cache=True) or not frappe.has_permission(dt, "read"):
            return
        rows = frappe.get_list(dt, filters=filters, fields=["name"], limit_page_length=1)
        action = dict(kind="list", doctype=dt, filters=filters, label="核对")
        steps.append(_step(label, "已找到" if rows else "待核对", ok if rows else missing, action, bool(rows)))

    scope = {"company": company}
    for label, dt, prefix in (("学年", "Academic Year", "year"), ("学期", "Academic Term", "term")):
        if not frappe.db.exists("DocType", dt, cache=True) or not frappe.has_permission(dt, "read"):
            continue
        filters = {f"{prefix}_start_date": ["<=", day], f"{prefix}_end_date": [">=", day], "docstatus": ["<", 2]}
        rows = frappe.get_list(dt, filters=filters, or_filters=[["company", "=", company],
            ["company", "is", "not set"]], fields=["name"], limit_page_length=2)
        detail = rows[0].name if len(rows)==1 else "当前日期有重叠，请核对适用范围。" if rows else "今天未匹配到记录，假期请核对下学期日期。"
        action = _open(dt, rows[0], "查看") if len(rows)==1 else dict(kind="list", doctype=dt, label="核对", filters=scope)
        steps.append(_step("当前"+label, "已匹配" if len(rows)==1 else "待核对", detail, action, len(rows)==1))

    batch = "Student Batch Name"
    if frappe.has_permission(batch, "read"):
        groups = frappe.get_list(batch, filters={**scope, "disabled": 0}, fields=["name", "start_date", "end_date"],
                                 limit_page_length=0)
        active = [g.name for g in groups if (not g.start_date or str(g.start_date)<=day)
                  and (not g.end_date or str(g.end_date)>=day)]
        steps.append(_step("在读班级", "已有班级" if active else "待核对", f"今天可见 {len(active)} 个有效班级。",
            dict(kind="list", doctype=batch, label="核对班级", filters=scope), bool(active)))
        if active:
            check("归班档案", "Student", {"enabled": 1, "custom_student_batch": ["in", active]},
                  "已找到归班的启用档案，请按实际入离园人数复核。", "未见归入有效班级的启用档案。")
    check("员工档案", "Employee", {**scope, "status": "Active"}, "已有在职员工。", "未见在职员工，请核对入职和园所。")
    check("现金与银行科目", "Account", {**scope, "is_group": 0, "disabled": 0, "account_type": ["in", ["Bank", "Cash"]]},
          "已找到现金或银行明细科目。", "未见可用现金或银行科目，请财务核对。")
    if site and site.service_mode != "园外供餐":
        stores = {site.raw_warehouse, site.kitchen_warehouse} - {None, ""}
        usable = frappe.get_list("Warehouse", filters={**scope, "name": ["in", sorted(stores)], "disabled": 0,
            "is_group": 0}, pluck="name", limit_page_length=2) if stores and frappe.has_permission("Warehouse","read") else []
        ready = len(usable) == 2
        steps.append(_step("原料仓与厨房仓", "已配置" if ready else "待核对",
            "两个仓库均可用。" if ready else "未匹配两个可见的本园明细仓，请核对仓库及权限。", _open(common.CANTEEN, site, "查看食堂"), ready))
        from tongjianyun.weekly_menu_checks import _standard
        ref = _standard(site.name)
        configured = bool(ref.get("template") or ref.get("rows"))
        steps.append(_step("供餐营养标准", "已配置" if configured else "待核对",
            ref.get("mode") or ("已设置自定义指标。" if configured else "请在周食谱的营养提醒中配置标准。"),
            dict(kind="list", doctype=common.WEEK, label="周食谱", filters={**scope, "custom_tjy_canteen": site.name})
            if frappe.has_permission(common.WEEK, "read") else None, configured))
        suppliers = _suppliers(company)
        if suppliers:
            missing = sorted(set(suppliers)-portal_suppliers(suppliers))
            steps.append(_step("供应商门户", "待核对" if missing else "已关联",
                f"可见 {len(suppliers)} 家，{len(missing)} 家未关联启用的门户账号。邮件或线下报价请另行确认。",
                dict(kind="list", doctype="Supplier", label="核对档案", filters={"name": ["in", missing or suppliers]}), not missing))
        steps.extend(_dry_run(site, suppliers, day))
    return dict(steps=steps, date=day)


def _dry_run(site, suppliers, day):
    """Use current business rules without creating an order or writing menus."""
    from tongjianyun import menu_recommendations as menu
    from tongjianyun.canteen_ops import reviewers, purchasing
    from tongjianyun.tongjianyun_supervision import admission_rules

    company = site.company
    if (frappe.has_permission("BOM", "read") and frappe.has_permission("Item", "read")
            and company in menu.company_choices()):
        found = False
        for age in menu.engine.AGES:
            doc = menu._document(company, age)
            if not doc.active_config:
                continue
            found = True
            trial = menu.preview(company, age)
            first = next((r["day"] for r in trial["cells"] if r["status"] in ("可填入", "待补充")), None)
            cells = [r for r in trial["cells"] if r["day"] == first and r["status"] in ("可填入", "待补充")]
            gaps = [r["slot"] for r in cells if r["status"] == "待补充"]
            detail = trial["catalog_message"] or (f"按规则试排 {first}，候选 {trial['candidates']} 道，"
                f"{len(cells) - len(gaps)}/{len(cells)} 餐可填入。" + ("待补：" + "、".join(gaps) if gaps else "")
                if cells else "未启用供餐日或餐次。")
            yield _step("试排一天 · " + age, "模拟", detail, done=bool(cells and not gaps))
        if not found:
            yield _step("试排一天", "待配置", "请在周食谱中启用适用年龄组的配餐规则。")
    if not frappe.has_permission(common.POLICY, "read"):
        return
    policy = common.active_policy(site.name, day, required=False)
    if not policy or not policy.has_permission("read"):
        yield _step("试走一笔 · 采购至结算", "待配置", "今天未找到可见的采购与财务规则。")
        return
    blocked = admission_rules.unavailable(company, suppliers, site.name, day) if suppliers else {}
    valid = [s for s in suppliers if s not in blocked and
             (not policy.require_supplier_credential or purchasing.credentials(site.name, s, day))]
    gaps = []
    if not policy.purchase_assignee:
        gaps.append("未指定采购受理人")
    if len(valid) < max(1, int(policy.min_quotations or 0)):
        gaps.append("当前可见的合资格供应商不足")
    if not policy.cost_center:
        gaps.append("缺少成本中心")
    if reviewers.issue(policy) or (policy.finance_reviewer and reviewers.conflicts(policy, policy.finance_reviewer)):
        gaps.append("财务审核人权限或制单回避冲突")
    yield _step("试走一笔 · 采购至结算", "模拟", "仅核对配置，不发单、不记账。"
                + ("；".join(gaps) if gaps else f"可见合资格供应商 {len(valid)} 家，受理人和成本中心已配置。"),
                _open(common.POLICY, policy, "查看规则"), not gaps)
