"""Per-school applications, approval and revocation. Only approved decisions affect procurement."""

from collections import defaultdict
import frappe
from frappe.utils import getdate, now_datetime
from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import (
    admission_rules as rules,
    diet_files,
    directory,
    geography,
    menu_access,
    regional_board as board,
    vendor_scope as vendors,
)

PAGE = "school-admissions"


def local_schools(vendor=None):
    portal = vendor is not None
    user = frappe.session.user
    if user in ("Guest", "Administrator"):
        return {}
    if portal:
        from tongjianyun import meal_supplier_portal as portal_service

        if (
            not isinstance(vendor, str)
            or not vendor
            or not c.restricted_supplier()
            or vendor not in c.allowed_values("Supplier")
        ):
            return {}
        portal_service._supplier_scope(vendor)
        from tongjianyun.tongjianyun_supplier.access import rights
        if "profile" not in rights(vendor):
            return {}
        companies = c.allowed_values("Company").intersection(
            vendors.affiliations([vendor]).get(vendor, set())
        )
    else:
        assigned = set(frappe.get_roles(user))
        if not assigned.intersection((roles.DIRECTOR, roles.BUYER)) or assigned.intersection(
            (*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES, roles.ADMIN)
        ):
            return {}
        if not frappe.db.exists("User", dict(name=user, enabled=1, user_type="System User")):
            return {}
        blocked, _ = menu_access.restrictions()
        companies = business_admin.allowed_companies(user) - blocked.get("Page:" + PAGE, set())
    settings = rules.policies(companies)
    if not settings:
        return {}
    hidden = set(
        frappe.get_all(
            geography.PROFILE, filters=dict(company=board._inside(settings), disabled=1), pluck="company"
        )
    )
    return {
        k: r
        for k, r in settings.items()
        if k not in hidden and r["portal_enabled" if portal else "school_enabled"]
    }


def _scope(mode, vendor=""):
    require(mode in ("region", "school", "portal") and isinstance(vendor, str), "请核对准入入口。")
    schools = {}
    admin = False
    if mode == "region":
        role, allowed = board._scope()
        rows, _ = directory._records(role, allowed)
        admin = role in directory.ADMIN
        for row in rows:
            rights = set(row["rights"])
            co = row["company"]
            if not co or row["disabled"] or "admissions" not in rights:
                continue
            schools[co] = dict(
                id=co,
                title=row["school_name"],
                area=row["area_label"],
                apply="admit_apply" in rights,
                block="admit_block" in rights,
                review="admit_review" in rights,
                first=admin,
                proof="vendor_proof" in rights,
                cert="vendor_cert" in rights,
                orders="orders" in rights,
            )
        settings = rules.policies(schools)
    else:
        settings = local_schools(vendor if mode == "portal" else None)
        director = mode == "school" and roles.DIRECTOR in frappe.get_roles()
        for co in settings:
            schools[co] = dict(
                id=co,
                title=co,
                area="",
                apply=True,
                review=False,
                first=director,
                block=False,
                proof=director,
                cert=director,
                orders=False,
            )
    permission(admin or schools, "未开通供应商准入权限。")
    for co, s in schools.items():
        policy = settings.get(co)
        s.update(
            flow=policy.review_mode if policy else rules.MODES[0], strict=bool(policy and policy.enforced)
        )
        if admin:
            s.update(
                school=bool(policy and policy.school_enabled),
                portal=bool(policy and policy.portal_enabled),
                version=str(policy.modified) if policy else "",
            )
    reg = frappe._dict(admin=admin, schools=schools, mode=mode)
    reg.vendors = vendors.partners(reg, vendor if mode == "portal" else None)
    if mode == "portal":
        permission(vendor in reg.vendors)
    return reg


@frappe.whitelist(methods=["POST"])
def configure(company, flow, strict, school, portal, version=""):
    directory._locked()
    reg = _scope("region")
    permission(reg.admin and isinstance(company, str) and company in reg.schools)
    require(
        flow in rules.MODES and all(str(x) in ("0", "1") for x in (strict, school, portal)),
        "请核对准入规则。",
    )
    require(flow == "区域审批" or int(school), "含学校审核的流程需开通学校端。")
    old = rules.policies([company]).get(company)
    require(version == (str(old.modified) if old else ""), "规则已变化，请刷新。")
    if (old.review_mode if old else rules.MODES[0]) != flow or (int(old.school_enabled) if old else 0) != int(
        school
    ):
        require(
            not frappe.db.exists(rules.CASE, dict(company=company, stage=board._inside(rules.PENDING))),
            "请先办结待审申请再变更审核方式或学校入口。",
        )
    doc = frappe.get_doc(rules.POLICY, old.name, for_update=True) if old else frappe.new_doc(rules.POLICY)
    doc.update(
        dict(
            company=company,
            review_mode=flow,
            enforced=int(strict),
            school_enabled=int(school),
            portal_enabled=int(portal),
        )
    )
    doc.save(ignore_permissions=True)
    directory._event("准入·规则", company, f"{flow} 强制 {strict} 学校 {school} 门户 {portal}", company)
    return True


def _operations(st, school, mode):
    if st.pending:
        return []
    options = []
    if school["apply"]:
        if st.status in ("待补充准入", "已清退"):
            options.append("准入")
        if st.status in ("已准入", "即将到期", "已过期"):
            options.append("续期")
        if mode == "region" and st.grant:
            options.extend(["恢复"] if st.status == "已暂停" else ["暂停"])
            options.append("清退")
    if school["block"]:
        options.append("解除黑名单" if st.status == "黑名单" else "列入黑名单")
        if st.status in ("已过期", "已暂停", "已清退"):
            options.append("存量履约")
    return options


def _actions(row, school, user):
    if row.stage not in rules.PENDING:
        return []
    if row.owner == user:
        return ["撤回"]
    if row.prechecker == user:
        return []
    if row.operation in rules.SPECIAL and not school["block"]:
        return []
    if (row.stage == rules.PENDING[0] and school["first"]) or (
        row.stage == rules.PENDING[1] and school["review"]
    ):
        return ["通过", "退回", "驳回"]
    return []


def _context(reg, company, vendor, rows, proofs):
    obj = reg.vendors[vendor]
    agreement = obj.agreements.get(company)
    school = reg.schools[company]
    today = getdate()
    st = rules.state(rows, today)
    valid = rules.qualified(proofs, today, agreement=agreement)
    relation = vendors.stage(agreement, today)
    title = obj.doc.supplier_name
    eligibility = "资质有效" if valid else "缺有效资质原件"
    history = []
    for row in sorted(rows, key=lambda r: r.creation, reverse=True):
        mine = row.owner == frappe.session.user
        if reg.mode == "portal" and not mine:
            continue
        history.append(
            dict(
                id=row.name,
                op=row.operation,
                stage=row.stage,
                flow=row.review_mode,
                origin=row.origin,
                created=str(row.creation),
                start=str(row.starts_on or ""),
                end=str(row.ends_on or ""),
                scope=row.supply_scope,
                reason=row.reason,
                note=row.decision_note,
                first_note=row.first_note,
                checked=str(row.prechecked_at or ""),
                decided=str(row.decided_at or ""),
                by=row.reviewer if reg.admin else "",
                first_by=row.prechecker if reg.admin else "",
                maker=row.owner if reg.admin else "",
                order=row.purchase_order if school["block"] else "",
                file=bool(row.file_kind and (mine or school["proof"])),
            )
        )
    pending = st.pending
    actions = _actions(pending, school, frappe.session.user) if pending else []
    ops = _operations(st, school, reg.mode)
    if obj.doc.disabled:
        ops = [o for o in ops if o not in (*rules.ISSUE, "恢复", "存量履约")]
    grant = st.grant
    rev = vendors.token(
        school["flow"],
        school["strict"],
        vendors.revision(obj),
        agreement and agreement.modified,
        sorted((r.name, str(r.modified)) for r in rows),
        sorted((r.name, str(r.modified)) for r in proofs),
        today,
    )
    return dict(
        company=company,
        vendor=vendor,
        school=school["title"],
        title=title,
        area=school["area"],
        version=rev,
        status=st.status,
        eligibility=eligibility,
        relation=relation,
        disabled=bool(obj.doc.disabled),
        scope=(grant and grant.supply_scope)
        or (agreement and agreement.supply_scope)
        or obj.profile.categories
        or "",
        start=str(grant.starts_on) if grant else "",
        end=str(grant.ends_on) if grant else "",
        pending=pending.stage if pending else "",
        operation=pending.operation
        if pending and (reg.mode != "portal" or pending.owner == frappe.session.user)
        else "",
        options=ops,
        actions=actions,
        history=history,
        exceptions=list(st.orders) if school["block"] else [],
        certs=[
            dict(
                id=r.name,
                site=r.canteen,
                kind=r.credential_type,
                end=str(r.to_date),
                start=str(r.from_date),
                original=bool(school["proof"] and reg.mode == "region"),
            )
            for r in proofs
        ]
        if school["cert"]
        else [],
    )


def _pair(reg, co, vendor):
    permission(
        isinstance(co, str)
        and co in reg.schools
        and vendor in reg.vendors
        and co in reg.vendors[vendor].visible
    )
    rows = rules.cases([co], [vendor])[co, vendor]
    proofs = rules.evidence([co], [vendor])[co, vendor]
    return _context(reg, co, vendor, rows, proofs), rules.state(rows, getdate()), proofs


@frappe.whitelist(methods=["GET"])
def listing(mode="region", vendor=""):
    reg = _scope(mode, vendor)
    cases = rules.cases(reg.schools, reg.vendors)
    proofs = rules.evidence(reg.schools, reg.vendors)
    rows = [
        _context(reg, co, key, cases[co, key], proofs[co, key])
        for key, obj in reg.vendors.items()
        for co in obj.visible
    ]
    if mode == "region":
        _performance(reg, rows)
        incidents = defaultdict(list)
        keys = {i["id"] for row in rows for i in row["history"] if i["op"] == "列入黑名单"}
        if keys:
            for alert in board._rows(
                "Error Log",
                dict(
                    reference_doctype=rules.CASE,
                    reference_name=board._inside(keys),
                    method="供应商黑名单拦截",
                ),
                "reference_name creation",
            ):
                incidents[alert.reference_name].append(str(alert.creation))
        for row in rows:
            events = [time for h in row["history"] for time in incidents.get(h["id"], ())]
            row.update(blocked_count=len(events), last_blocked=max(events, default=""))
    return dict(admin=reg.admin, schools=list(reg.schools.values()), rows=rows, today=str(getdate()))


def _performance(reg, rows):
    companies = [k for k, s in reg.schools.items() if s["orders"]]
    if not companies or not rows:
        return
    counts = defaultdict(lambda: [0, 0])
    for doc in board._rows(
        "Purchase Order",
        dict(
            docstatus=1,
            company=board._inside(companies),
            supplier=board._inside(reg.vendors),
            custom_meal_week=("is", "set"),
        ),
        "company supplier per_received custom_meal_week",
    ):
        pair = counts[doc.company, doc.supplier]
        pair[0] += 1
        pair[1] += int(float(doc.per_received or 0) >= 100)
    for r in rows:
        if r["company"] in companies:
            r["orders"], r["received"] = counts[r["company"], r["vendor"]]


def _verify(reg, co, vendor, st, op, last, order, proofs, final):
    today = getdate()
    obj = reg.vendors[vendor]
    agreement = obj.agreements.get(co)
    if op in (*rules.ISSUE, "恢复", "存量履约"):
        require(not obj.doc.disabled, "该供应商已停用。")
        require(last and getdate(last) >= today, "有效期已过，请重新申请。")
    if op in (*rules.ISSUE, "恢复"):
        require(not agreement or vendors.stage(agreement, today) == "合作中", "请核对合作状态及合同期限。")
        require(
            not agreement or not agreement.ends_on or getdate(agreement.ends_on) >= getdate(last),
            "截止日不能晚于合作合同结束日。",
        )
        if op == "续期":
            require(
                st.grant and getdate(last) > getdate(st.grant.ends_on), "续期截止日必须晚于原准入截止日。"
            )
        if final:
            require(
                rules.qualified(proofs, today, agreement=agreement),
                "请先在本校供应商资质台账提交有效证照及私有原件。",
            )
    if op == "存量履约":
        po = frappe.db.get_value(
            "Purchase Order",
            dict(name=order, company=co, supplier=vendor, docstatus=1),
            ["name", "custom_meal_week", "per_received", "status", "creation"],
            as_dict=True,
        )
        require(
            po
            and po.custom_meal_week
            and float(po.per_received or 0) < 100
            and po.status not in ("Closed", "On Hold")
            and frappe.db.exists(c.WEEK, dict(name=po.custom_meal_week, company=co, docstatus=1)),
            "请填写该校同一供应商未收齐的有效膳食采购单。",
        )
        require(order not in st.orders, "该订单已有有效的专项履约许可。")


def _basis(reg, company, vendor, proofs):
    obj = reg.vendors[vendor]
    agreement = obj.agreements.get(company)
    return vendors.token(
        vendors.revision(obj),
        agreement and agreement.modified,
        sorted((r.name, str(r.modified), r.evidence) for r in proofs),
    )


@frappe.whitelist(methods=["POST"])
def submit(
    company,
    vendor,
    version,
    operation,
    reason,
    mode="region",
    scope="",
    last="",
    order="",
    attachment="",
    kind="",
):
    directory._locked()
    reg = _scope(mode, vendor)
    row, st, proofs = _pair(reg, company, vendor)
    require(row["version"] == version, "记录或资质已变化，请刷新。")
    permission(operation in row["options"], "当前状态或权限不允许该申请。")
    date = vendors.period(str(getdate()), last, True)[1] if operation in (*rules.ISSUE, "存量履约") else None
    note = vendors.text(reason, 400, True)
    scope = vendors.text(scope, 240, True) if operation in rules.ISSUE else ""
    order = vendors.text(order, 140, True) if operation == "存量履约" else ""
    flow = "区域审批" if operation in rules.SPECIAL else reg.schools[company]["flow"]
    if operation == "恢复":
        date = st.grant.ends_on
    _verify(reg, company, vendor, st, operation, date, order, proofs, False)
    doc = frappe.get_doc(
        dict(
            doctype=rules.CASE,
            company=company,
            supplier=vendor,
            operation=operation,
            review_mode=flow,
            origin={"school": "学校", "region": "区域监管", "portal": "供应商门户"}[mode],
            ends_on=date,
            stage=rules.PENDING[int(flow == "区域审批")],
            reason=note,
            supply_scope=scope,
            purchase_order=order,
            evidence=diet_files.original(attachment, kind),
            file_kind=kind,
        )
    )
    doc.insert(ignore_permissions=True)
    directory._event("准入·提交" + operation, doc.name, vendor, company)
    return doc.name


@frappe.whitelist(methods=["POST"])
def decide(company, vendor, version, action, note, mode="region"):
    directory._locked()
    reg = _scope(mode, vendor)
    row, st, proofs = _pair(reg, company, vendor)
    require(row["version"] == version, "审核依据已变化，请刷新后重新核对。")
    permission(action in row["actions"], "请由另一名获授权人员审核，申请人只能撤回。")
    note = vendors.text(note, 400, True)
    pending = st.pending
    update = dict(reviewer=frappe.session.user, decided_at=now_datetime(), decision_note=note)
    if action == "通过":
        _verify(
            reg, company, vendor, st, pending.operation, pending.ends_on, pending.purchase_order, proofs, True
        )
        basis = _basis(reg, company, vendor, proofs)
        if pending.stage == rules.PENDING[0] and pending.review_mode == "两级审批":
            update = dict(
                stage=rules.PENDING[1],
                basis=basis,
                prechecker=frappe.session.user,
                prechecked_at=now_datetime(),
                first_note=note,
            )
        else:
            if pending.prechecker and pending.operation in (*rules.ISSUE, "恢复"):
                require(basis == pending.basis, "初审后企业、合作或资质资料变化，请退回重新申请。")
            update.update(stage="已通过", starts_on=getdate(), basis=basis)
    else:
        update.update(stage={"退回": "已退回", "驳回": "已驳回", "撤回": "已撤回"}[action])
    frappe.db.set_value(rules.CASE, pending.name, update)
    directory._event("准入·" + pending.operation + action, pending.name, vendor + " · " + note[:240], company)
    return update["stage"]


@frappe.whitelist(methods=["POST"])
def original(company, vendor, key, mode="region"):
    directory._locked()
    reg = _scope(mode, vendor)
    row, _, _ = _pair(reg, company, vendor)
    permission(any(i["id"] == key and i["file"] for i in row["history"]))
    record = frappe.db.get_value(
        rules.CASE, dict(name=key, company=company, supplier=vendor), ["file_kind", "evidence"], as_dict=True
    )
    permission(record and record.evidence and record.file_kind in ("pdf", "png", "jpg"))
    directory._event("准入·查看附件", key, vendor, company)
    return dict(kind=record.file_kind, content=record.evidence)


@frappe.whitelist(methods=["POST"])
def regional_batch(vendor, selection, operation, note, scope="", last=""):
    """One vendor, explicit schools and versions. A single rejection rolls the whole request back."""
    directory._locked()
    choices = directory._object(selection)
    require(
        1 < len(choices) <= 100
        and operation in ("准入", "续期", "通过", "退回", "驳回", "列入黑名单", "解除黑名单"),
        "请选择同一家企业的 2 至 100 所学校。",
    )
    for co, version in choices.items():
        if operation in ("通过", "退回", "驳回"):
            decide(co, vendor, version, operation, note)
        else:
            submit(co, vendor, version, operation, note, scope=scope, last=last)
    return len(choices)
