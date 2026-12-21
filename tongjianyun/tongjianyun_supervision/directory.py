"""School registry. Only the endpoints here can write the private registry tables."""

import csv
import hashlib
import io
import re

import frappe
from frappe.utils import getdate, today

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import geography as geo, regional_board as board

ACCESS = "Tongjianyun School Access"
EVENT = "Tongjianyun School Event"
ADMIN = ("系统管理员", roles.ADMIN)
ACTIONS = ("read", "create", "edit", "disable", "import", "export", "menus", "staff", "workers", "health_proof", "students", "leaves", "attendance", "leave_reason", "companion", "visit", "meal_media", "dishes", "dish_cost", "meal_cost", "guide_editor", "foods", "food_edit", "food_assign", "food_nutrition", "food_review", "pricing", "pricing_write", "pricing_review", "funds", "fund_detail", "fund_export", "expenses", "expense_detail", "expense_proof", "expense_export", "stock_funds", "stock_detail", "stock_export", "inv_reports", "inv_amount", "inv_export", "inv_archive", "meal_balance", "balance_export", "balance_basis", "balance_rule", "settlements", "settle_detail", "settle_proof", "settle_export", "video", "video_live", "video_manage", "video_patrol", "video_audit", "alarms", "alarm_image", "alarm_handle", "alarm_review", "ledgers", "ledger_media", "ledger_assign", "ledger_review", "ledger_export", "bureau", "bureau_media", "bureau_export", "bureau_archive", "nr_week", "nr_month", "cockpit", "complaints", "complaint_follow", "complaint_review", "complaint_contact", "complaint_media", "complaint_export", "warnings", "warn_cycles", "warn_people", "warn_edit", "warn_assign", "warn_review", "nr_export", "nr_return", "orders", "order_export", "vendors", "vendor_add", "vendor_edit", "vendor_cert", "vendor_proof", "vendor_cert_edit", "rates", "rate_write", "rate_review", "rate_export", "admissions", "admit_apply", "admit_review", "admit_block", "receipts", "receipt_amount", "receipt_proof", "receipt_export", "tickets", "ticket_download", "ticket_export")
INSPECTION_RIGHTS = {"read", "workers", "health_proof", "students", "leaves", "attendance", "leave_reason", "companion", "visit", "meal_media", "dishes", "dish_cost", "meal_cost", "foods", "pricing", "funds", "expenses", "stock_funds", "inv_reports", "meal_balance", "settlements", "video", "video_live", "alarms", "alarm_image", "ledgers", "ledger_media", "bureau", "bureau_media", "nr_week", "nr_month", "cockpit", "complaints", "warnings", "warn_cycles", "warn_people", "orders", "vendors", "vendor_cert", "vendor_proof", "rates", "admissions", "receipts", "receipt_amount", "receipt_proof", "tickets"}
OPTIONS = {
    "stage": [
        "幼儿园",
        "小学",
        "初中",
        "高中",
        "九年一贯制",
        "十二年一贯制",
        "完全中学",
        "中职",
        "特殊教育",
        "其他",
    ],
    "ownership": ["公办", "民办", "其他"],
    "school_mode": ["全日制", "寄宿制", "走读与寄宿", "其他"],
}
LABELS = dict(
    school_name="学校名称",
    school_code="学校编码",
    short_name="简称",
    credit_code="统一社会信用代码",
    stage="学段",
    ownership="办学性质",
    school_mode="办学形式",
    area="区划代码",
    authority="主管部门",
    principal="校长或园长",
    contact="联系人",
    phone="联系电话",
    address="详细地址",
)
IDENTITY = {"school_name", "school_code", "credit_code", "area", "authority"}
REQUIRED = (
    "school_name",
    "school_code",
    "stage",
    "ownership",
    "school_mode",
    "area",
    "authority",
    "principal",
    "contact",
    "phone",
    "address",
)
HEADERS = dict(key="档案标识", version="数据版本", company="关联公司", **LABELS)
LIMIT = 500


def _object(value):
    if isinstance(value, str):
        value = frappe.parse_json(value)
    require(isinstance(value, dict), "请检查提交内容。")
    return value


def _locked():
    # Serialise all registry writers, including imports and revocations, before reading scope/versions.
    frappe.db.get_value("Role", roles.ADMIN, "name", for_update=True)


def _event(action, target, summary="", company=None):
    frappe.get_doc(
        dict(
            doctype=EVENT,
            operator=frappe.session.user,
            event_type=action,
            target=target,
            company=company or "",
            summary=summary,
        )
    ).insert(ignore_permissions=True)


def _actor():
    user = frappe.session.user
    assigned = set(frappe.get_roles(user))
    if user != "Administrator" and roles.DIRECTOR in assigned and roles.ADMIN not in assigned:
        permission(
            assigned.isdisjoint((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES))
            and frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"})
            and frappe.db.exists("Role", {"name": roles.DIRECTOR, "disabled": 0})
        )
        return roles.DIRECTOR, business_admin.allowed_companies(user)
    return board._scope()


def _manager():
    permission(_actor()[0] in ADMIN, "仅童健云管理员可以办理此操作。")


def _grant_key(user, company):
    return hashlib.sha256(f"{user}\0{company}".encode()).hexdigest()


def _boundary(role, place):
    if role not in roles.SUPERVISION_ROLES[:2]:
        return ""
    length = 2 if role == "市级监管员" else 3
    codes = (place or {}).get("codes", [])
    return "/".join(codes[:length]) if len(codes) >= length else None


def _rights(role, grant, location):
    if role in ADMIN:
        return list(ACTIONS)
    if role == roles.DIRECTOR:
        return ["read", "create", "edit"]
    if not grant or grant.assigned_role != role or (grant.jurisdiction or "") != _boundary(role, location):
        return []
    rights = set((grant.actions or "").split(","))
    if "read" not in rights:
        return []
    if role == "监管检查员":
        rights &= INSPECTION_RIGHTS
    if "meal_cost" not in rights or role not in roles.SUPERVISION_ROLES[:2]:
        rights.discard("guide_editor")
    if "foods" not in rights:
        rights -= {"food_edit", "food_assign", "food_nutrition", "food_review"}
    if "food_nutrition" not in rights:
        rights.discard("food_review")
    if "ledgers" not in rights:
        rights.discard("bureau")
    if "bureau" not in rights:
        rights -= {"bureau_media", "bureau_export", "bureau_archive"}
    if "ledger_media" not in rights:
        rights.discard("bureau_media")
    if "ledger_export" not in rights:
        rights.discard("bureau_export")
    if not {"nr_week", "nr_month"}.intersection(rights):
        rights -= {"nr_export", "nr_return"}
    if "complaints" not in rights:
        rights -= {"complaint_follow", "complaint_review", "complaint_contact", "complaint_media", "complaint_export"}
    if "warnings" not in rights:
        rights -= {"warn_cycles", "warn_people", "warn_edit", "warn_assign", "warn_review"}
    if not {"warn_cycles", "warn_people"} <= rights:
        rights.discard("warn_edit")
    if "ledgers" not in rights:
        rights -= {"ledger_media", "ledger_assign", "ledger_review", "ledger_export"}
    if "ledger_media" not in rights:
        rights.discard("ledger_review")
    if "alarms" not in rights:
        rights.discard("alarm_image")
    if "alarm_image" not in rights:
        rights -= {"alarm_handle", "alarm_review"}
    if "video" not in rights:
        rights -= {"video_live", "video_manage", "video_audit"}
    if "video_live" not in rights:
        rights.discard("video_patrol")
    if "settlements" not in rights:
        rights.discard("settle_detail")
    if "settle_detail" not in rights:
        rights -= {"settle_proof", "settle_export"}
    if "meal_balance" not in rights:
        rights -= {"balance_export", "balance_basis", "balance_rule"}
    if role not in roles.SUPERVISION_ROLES[:2]:
        rights.discard("balance_rule")
    if "inv_reports" not in rights:
        rights -= {"inv_amount", "inv_export", "inv_archive"}
    if "stock_funds" not in rights:
        rights.discard("stock_detail")
    if "stock_detail" not in rights:
        rights.discard("stock_export")
    if "expenses" not in rights:
        rights.discard("expense_detail")
    if "expense_detail" not in rights:
        rights -= {"expense_proof", "expense_export"}
    if "funds" not in rights:
        rights.discard("fund_detail")
    if "fund_detail" not in rights:
        rights.discard("fund_export")
    if "pricing" not in rights or role not in roles.SUPERVISION_ROLES[:2]:
        rights -= {"pricing_write", "pricing_review"}
    if "vendors" not in rights:
        rights -= {"vendor_add", "vendor_edit", "vendor_cert", "rates", "admissions"}
    if "admissions" not in rights:
        rights -= {"admit_apply", "admit_review", "admit_block"}
    if "rates" not in rights:
        rights -= {"rate_write", "rate_review", "rate_export"}
    if "vendor_cert" not in rights:
        rights.discard("vendor_proof")
    if "vendor_proof" not in rights:
        rights.discard("vendor_cert_edit")
    if "receipts" not in rights:
        rights -= {"receipt_amount", "receipt_export"}
    if "tickets" not in rights:
        rights.discard("ticket_export")
    if not rights.intersection({"tickets", "receipts"}):
        rights.discard("receipt_proof")
    if "receipt_proof" not in rights:
        rights.discard("ticket_download")
    if "orders" not in rights:
        rights.discard("order_export")
    if "workers" not in rights:
        rights.discard("health_proof")
    if "dishes" not in rights:
        rights.discard("dish_cost")
    if "companion" not in rights:
        rights -= {"visit", "meal_media"}
    if "leaves" not in rights:
        rights.discard("leave_reason")
    return [a for a in ACTIONS if a in rights]


def _records(role, allowed, detail=False):
    schools, sites = board._schools(role, allowed)
    if not schools and role not in ADMIN:
        return [], {}
    areas = geo.paths()
    profiles = frappe.get_all(
        geo.PROFILE,
        fields=["name", "company", "modified", "disabled", *LABELS],
        filters={} if role in ADMIN else {"company": ["in", list(schools)]},
    )
    linked = {p.company: p for p in profiles if p.company}
    grants = {}
    if role in roles.SUPERVISION_ROLES:
        grants = {
            g.company: g
            for g in frappe.get_all(
                ACCESS,
                filters={"subject": frappe.session.user},
                fields=["company", "assigned_role", "actions", "jurisdiction"],
            )
        }
    rows = []
    visible_codes = set()

    def append(company, profile):
        src = profile or frappe._dict()
        location = areas.get(src.area)
        rights = _rights(role, grants.get(company), location)
        if not rights:
            return
        if location:
            visible_codes.update(location["codes"])
        values = {k: src.get(k) or "" for k in LABELS}
        values["school_name"] = values["school_name"] or company
        missing = [LABELS[k] for k in REQUIRED if not values[k]]
        if not company:
            missing.append("关联公司")
        school = schools.get(company, {})
        rows.append(
            dict(
                **values,
                company=company,
                key="p:" + src.name if profile else "c:" + company,
                version=str(src.modified) if profile else "",
                disabled=bool(src.disabled),
                area_label=location["label"] if location else "",
                rights=rights,
                missing=missing,
                students=None,
                classes=None,
                sites=len(school.get("sites", [])),
                campuses=[],
                canteens=[],
            )
        )

    for company in schools:
        append(company, linked.get(company))
    if role in ADMIN:
        for profile in profiles:
            if not profile.company:
                append("", profile)
    if detail:
        by_company = {r["company"]: r for r in rows if r["company"]}
        if by_company:
            board._enrollment({k: schools[k] for k in by_company}, getdate(today()))
            for company, row in by_company.items():
                row.update(students=schools[company].get("students"), classes=schools[company].get("class_count"))
        for site, _ in sites.values():
            if site.company in by_company:
                by_company[site.company]["canteens"].append(
                    dict(
                        name=site.name,
                        title=site.canteen_name,
                        mode=site.service_mode,
                        city=site.region,
                        district=site.district,
                    )
                )
        campus_enabled = _has_campus()
        if by_company and campus_enabled:
            fields = ["company", "campus_name", "campus_code", "is_main_campus"]
            filters = {"company": ["in", list(by_company)]}
            if role in ADMIN:
                fields.extend(["name", "modified", "disabled", "address_line_1", "phone"])
            else:
                filters["disabled"] = 0
            for c in frappe.get_all("Campus", filters=filters, fields=fields, order_by="campus_name"):
                item = dict(title=c.campus_name, code=c.campus_code, main=bool(c.is_main_campus))
                if role in ADMIN:
                    item.update(
                        key=c.name,
                        version=str(c.modified),
                        disabled=bool(c.disabled),
                        address=c.address_line_1 or "",
                        phone=c.phone or "",
                    )
                by_company[c.company]["campuses"].append(item)
        if by_company and frappe.db.exists("DocType", "Employee"):
            for row in by_company.values():
                row["employees"] = 0
            for group in frappe.get_all(
                "Employee",
                filters={"company": ["in", list(by_company)], "status": "Active"},
                fields=["company", {"COUNT": "name", "as": "total"}],
                group_by="company",
            ):
                by_company[group.company]["employees"] = group.total
    if role not in ADMIN:
        areas = {k: v for k, v in areas.items() if k in visible_codes}
    return rows, areas


@frappe.whitelist(methods=["GET"])
def directory():
    role, allowed = _actor()
    rows, areas = _records(role, allowed, detail=True)
    return dict(
        role=role,
        admin=role in ADMIN,
        campus_access=role in ADMIN and _has_campus(),
        canteen_access=role not in roles.SUPERVISION_ROLES and frappe.has_permission(board.c.CANTEEN, "read"),
        rows=rows,
        areas=sorted(areas.values(), key=lambda a: a["codes"]),
        fields=LABELS,
        locked=sorted(IDENTITY),
        required=list(REQUIRED),
        options=OPTIONS,
        headers=list(HEADERS.values()),
        actions=list(ACTIONS),
    )


@frappe.whitelist(methods=["POST"])
def area_save(data):
    _locked()
    _manager()
    code, title, action = geo.save_area(_object(data))
    _event(action, code, title)
    return code


def _validate(values, areas):
    require(values["school_name"], "请填写学校名称。")
    require(
        not values["school_code"] or re.fullmatch(r"[A-Za-z0-9_-]{2,48}", values["school_code"]),
        "学校编码限 2 至 48 位字母、数字、下划线或短横线。",
    )
    require(
        not values["credit_code"] or re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}", values["credit_code"]),
        "统一社会信用代码应为 18 位大写字母或数字。",
    )
    require(not values["phone"] or re.fullmatch(r"[+0-9 ()\-转]{5,32}", values["phone"]), "请检查联系电话。")
    for field, choices in OPTIONS.items():
        require(not values[field] or values[field] in choices, "请选择有效的" + LABELS[field] + "。")
    area = values["area"]
    if area:
        require(
            area in areas and not areas[area]["disabled"] and len(areas[area]["codes"]) >= 3,
            "学校须关联有效区县或乡镇街道。",
        )


def _plan(data, index, areas, admin, importing=False):
    require(not set(data).difference(HEADERS), "包含不可写入的字段。")
    require(all(isinstance(v, str) for v in data.values()), "资料字段必须是文字。")
    key = data.get("key", "")
    current = index.get(key)
    permission(current or (not key and admin), "学校不可用或没有维护权限，请刷新。")
    old = current or {}
    require(data.get("version", "") == old.get("version", ""), "档案已变更，请刷新后重试。")
    action = "edit" if key.startswith("p:") else "create"
    rights = old.get("rights", ACTIONS)
    permission(action in rights and (not importing or "import" in rights))
    require(not old.get("disabled"), "请先启用该学校档案。")
    company = data.get("company", old.get("company", ""))
    if company != old.get("company", ""):
        permission(admin and not old.get("company") and "c:" + company in index, "只能关联尚未建档的学校公司。")
    values = {}
    for field in LABELS:
        value = data.get(field, old.get(field, "")).strip()
        require(
            len(value) <= (500 if field == "address" else 140) and not re.search(r"[\x00-\x1f<>]", value),
            "请检查" + LABELS[field] + "的长度和内容。",
        )
        if not admin and field in IDENTITY:
            permission(value == (old.get(field) or ""), "学校身份、区划和主管部门由管理员维护。")
        values[field] = value
    _validate(values, areas)
    if company and values["area"] and (values["area"] != old.get("area") or not old.get("company")):
        place = areas[values["area"]]
        for site in frappe.get_all(
            board.c.CANTEEN, filters={"company": company, "disabled": 0}, fields=["region", "district"]
        ):
            require(
                (not site.region or site.region == place["city"])
                and (not site.district or site.district == place["district"]),
                "学校区划与启用食堂不一致，请先核对食堂档案。",
            )
    if not company:
        require(values["school_code"], "独立建档请填写学校编码。")
    for field in ("school_code", "credit_code"):
        values[field] = values[field] or None
    changed = [
        label
        for field, label in HEADERS.items()
        if field in values and (old.get(field) or "") != (values[field] or "")
    ]
    if company != old.get("company", ""):
        changed.append("关联公司")
    # None lets Frappe fill optional links from user defaults on insert. An explicit
    # empty link keeps the school independent and is stored as NULL for unique Company.
    return dict(key=key, company=company, values=values, changed=changed, action=action)


def _unique(plans):
    for field in ("key", "company", "school_code", "credit_code"):
        seen = set()
        for plan in plans:
            value = plan.get(field) or plan["values"].get(field)
            if not value:
                continue
            require(value.casefold() not in seen, "同一批次中学校、关联公司或编码重复。")
            seen.add(value.casefold())
            if field == "key":
                continue
            existing = frappe.db.get_value(geo.PROFILE, {field: value}, "name")
            require(not existing or "p:" + existing == plan["key"], "学校编码、信用代码或关联公司已占用。")


def _apply(plan, importing=False):
    creating = plan["action"] == "create"
    if not creating and not plan["changed"]:
        return plan["key"]
    doc = frappe.new_doc(geo.PROFILE) if creating else frappe.get_doc(geo.PROFILE, plan["key"][2:])
    doc.update(dict(company=plan["company"], **plan["values"]))
    doc.save(ignore_permissions=True)
    _event(
        ("导入" if importing else "") + ("建档" if creating else "修改档案"),
        doc.school_name,
        "、".join(plan["changed"]),
        doc.company,
    )
    return "p:" + doc.name


def _context():
    role, allowed = _actor()
    rows, areas = _records(role, allowed)
    return {r["key"]: r for r in rows}, areas, role in ADMIN


@frappe.whitelist(methods=["POST"])
def save_school(data):
    _locked()
    plan = _plan(_object(data), *_context())
    _unique([plan])
    return _apply(plan)


@frappe.whitelist(methods=["POST"])
def toggle_school(key, version):
    _locked()
    index, _, _ = _context()
    row = index.get(key) if isinstance(key, str) else None
    permission(row and key.startswith("p:") and "disable" in row["rights"])
    require(row["version"] == version, "档案已变更，请刷新。")
    doc = frappe.get_doc(geo.PROFILE, key[2:])
    doc.disabled = int(not row["disabled"])
    doc.save(ignore_permissions=True)
    _event("停用档案" if doc.disabled else "启用档案", doc.school_name, company=doc.company)
    return bool(doc.disabled)


def _cell(text):
    # Text prefix preserves leading zeros in spreadsheets and prevents formulas.
    text = str(text or "")
    if text.lstrip().startswith(("=", "+", "-", "@", "'", "\t", "\r")) or re.fullmatch(
        r"0[0-9]+|[0-9]{12,}", text
    ):
        return "'" + text
    return text


def _uncell(text):
    return text[1:] if text.startswith("'") and _cell(text[1:]) == text else text


@frappe.whitelist(methods=["POST"])
def export_schools(keys):
    if isinstance(keys, str):
        keys = frappe.parse_json(keys)
    require(
        isinstance(keys, list) and 0 < len(keys) <= LIMIT and all(isinstance(k, str) for k in keys),
        "请一次选择 1 至 500 所学校。",
    )
    index, _, _ = _context()
    permission(all(k in index and "export" in index[k]["rights"] for k in keys))
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(HEADERS.values())
    for key in keys:
        row = index[key]
        writer.writerow([_cell(row.get(k)) for k in HEADERS])
        _event("导出档案", row["school_name"], company=row["company"])
    return stream.getvalue()


def _csv_rows(content):
    require(isinstance(content, str) and len(content) <= 1_500_000, "请使用不超过 1.5 MB 的 UTF-8 CSV。")
    try:
        reader = csv.reader(io.StringIO(content.lstrip("\ufeff")), strict=True)
        require(next(reader, []) == list(HEADERS.values()), "请使用下载的模板，保持列名和顺序不变。")
        entries = []
        for row in reader:
            if not any(row):
                continue
            require(len(row) == len(HEADERS), f"第 {reader.line_num} 行列数不正确。")
            entries.append(dict(zip(HEADERS, map(_uncell, row))))
            require(len(entries) <= LIMIT, "一次最多导入 500 所学校。")
        require(entries, "文件没有学校资料。")
        return entries
    except csv.Error:
        frappe.throw("无法解析 CSV，请检查引号及文件格式。")


@frappe.whitelist(methods=["POST"])
def import_schools(content, mode="preview"):
    require(mode in ("preview", "apply"), "请先预览导入。")
    if mode == "apply":
        _locked()
    index, areas, admin = _context()
    plans = []
    for i, row in enumerate(_csv_rows(content), 2):
        if not row["key"] and row["company"]:
            row["key"] = "c:" + row["company"]
        try:
            plans.append(_plan(row, index, areas, admin, importing=True))
        except frappe.ValidationError as exc:
            frappe.throw(f"第 {i} 行需修正。{exc}")
    _unique(plans)
    creates = sum(p["action"] == "create" for p in plans)
    edits = sum(p["action"] == "edit" and bool(p["changed"]) for p in plans)
    if mode == "apply":
        for plan in plans:
            _apply(plan, importing=True)
    return dict(creates=creates, edits=edits, unchanged=len(plans) - creates - edits)


@frappe.whitelist(methods=["GET"])
def history():
    _manager()
    return frappe.get_all(
        EVENT,
        fields=["creation", "event_type", "operator", "target", "summary", "company"],
        order_by="creation desc",
        limit_page_length=200,
    )


@frappe.whitelist(methods=["GET"])
def access_list():
    _manager()
    # Only independent regulators who already hold a school-specific permission can be delegated.
    users = set(
        frappe.get_all(
            "Has Role", filters={"parenttype": "User", "role": ["in", roles.SUPERVISION_ROLES]}, pluck="parent"
        )
    )
    grants = frappe.get_all(ACCESS, fields=["name", "subject", "company", "assigned_role", "actions", "modified"])
    candidates = []
    if users:
        enabled = frappe.get_all(
            "User",
            filters={"name": ["in", list(users)], "enabled": 1, "user_type": "System User"},
            fields=["name", "full_name"],
            order_by="name",
        )
        permissions = frappe.get_all(
            "User Permission",
            filters={"user": ["in", list(users)]},
            fields=["user", "allow", "for_value", "apply_to_all_doctypes", "applicable_for"],
        )
        for user in enabled:
            role = roles.supervision_role(frappe.get_roles(user.name))
            limits = [p for p in permissions if p.user == user.name]
            if (
                role
                and limits
                and all(p.allow == "Company" and p.apply_to_all_doctypes and not p.applicable_for for p in limits)
            ):
                candidates.append(
                    dict(
                        user=user.name,
                        title=user.full_name,
                        role=role,
                        companies=sorted({p.for_value for p in limits if p.for_value}),
                    )
                )
    for grant in grants:
        grant["version"] = str(grant.pop("modified"))
    return dict(candidates=candidates, grants=grants)


@frappe.whitelist(methods=["POST"])
def set_access(data):
    _locked()
    _manager()
    data = _object(data)
    user, company, actions = (data.get(k) for k in ("user", "company", "actions"))
    require(
        all(isinstance(k, str) and k and len(k) <= 140 for k in (user, company))
        and isinstance(actions, list)
        and all(k in ACTIONS for k in actions),
        "请检查账号、学校和操作范围。",
    )
    key = _grant_key(user, company)
    old = frappe.db.get_value(ACCESS, key, ["name", "modified"], as_dict=True)
    require((str(old.modified) if old else "") == data.get("version", ""), "授权已变更，请刷新。")
    if not actions:
        require(old, "授权已撤销。")
        frappe.delete_doc(ACCESS, key, ignore_permissions=True)
        _event("撤销授权", user, company=company)
        return True
    role, allowed = board._scope(user)
    permission(role in roles.SUPERVISION_ROLES and company in allowed and "read" in actions)
    permission(role != "监管检查员" or set(actions) <= INSPECTION_RIGHTS, "监管检查员只允许查看。")
    require("admissions" not in actions or "vendors" in actions, "准入查看需先开通供应商档案。")
    require("admissions" in actions or not {"admit_apply", "admit_review", "admit_block"}.intersection(actions),
            "请先授权查看供应商准入。")
    require("rates" not in actions or "vendors" in actions, "供货价查看需先开通供应商档案。")
    require("rates" in actions or not {"rate_write","rate_review","rate_export"}.intersection(actions),
            "请先授权查看供应商供货价。")
    require("vendors" in actions or not {"vendor_add","vendor_edit","vendor_cert"}.intersection(actions),
            "请先开通供应商档案查看权限。")
    require("vendor_proof" not in actions or "vendor_cert" in actions, "请先开通供应商资质查看权限。")
    require("vendor_cert_edit" not in actions or "vendor_proof" in actions, "维护资质须先授权查看证照原件。")
    require("tickets" in actions or "ticket_export" not in actions, "请先开通入库票证监管。")
    require("receipt_proof" not in actions or {"tickets","receipts"}.intersection(actions), "请先开通入库单或票证监管。")
    require("ticket_download" not in actions or "receipt_proof" in actions, "下载前请先开通票证原件预览。")
    require("receipts" in actions or not {"receipt_amount", "receipt_export"}.intersection(actions),
            "请先授权查看入库单。")
    require("inv_reports" in actions or not {"inv_amount", "inv_export", "inv_archive"}.intersection(actions),
            "请先授权查看库存报表。")
    require("ledgers" in actions or "bureau" not in actions, "请先授权台账监管。")
    require("bureau" in actions or not {"bureau_media", "bureau_export", "bureau_archive"}.intersection(actions),
            "请先授权监管局报表。")
    require("bureau_media" not in actions or "ledger_media" in actions, "请先授权查看台账照片。")
    require("bureau_export" not in actions or "ledger_export" in actions, "请先授权台账导出。")
    require({"nr_week", "nr_month"}.intersection(actions) or not {"nr_export","nr_return"}.intersection(actions),
            "请先授予周报或月报查看权限。")
    require("complaints" in actions or not {"complaint_follow", "complaint_review", "complaint_contact", "complaint_media", "complaint_export"}.intersection(actions),
            "请先开通投诉记录查看。")
    require("warnings" in actions or not {"warn_cycles","warn_people","warn_edit","warn_assign","warn_review"}.intersection(actions),
            "请先授权预警监管查看。")
    require("warn_edit" not in actions or {"warn_cycles","warn_people"} <= set(actions),
            "维护预警需要查看周期和接收配置。")
    require("ledgers" in actions or not {"ledger_media","ledger_assign","ledger_review","ledger_export"}.intersection(actions),
            "请先授权台账监管查看。")
    require("ledger_review" not in actions or "ledger_media" in actions, "复核台账整改需要查看整改证据。")
    require("alarm_image" not in actions or "alarms" in actions, "请先授权 AI 报警查看。")
    require("alarm_image" in actions or not {"alarm_handle", "alarm_review"}.intersection(actions),
            "核实报警、下发或复核整改需先授权查看抓拍和整改图片。")
    require("video" in actions or not {"video_live", "video_manage", "video_audit"}.intersection(actions),
            "请先开通视频设备目录与状态。")
    require("video_patrol" not in actions or "video_live" in actions, "巡查登记需先授权实时视频调阅。")
    require("settle_detail" not in actions or "settlements" in actions, "查看结算明细需先授权线上结算汇总。")
    require("settle_detail" in actions or not {"settle_proof", "settle_export"}.intersection(actions),
            "查看结算凭证或导出报表需先授权结算明细。")
    require("meal_balance" in actions or not {"balance_export", "balance_basis", "balance_rule"}.intersection(actions),
            "请先授权膳食经费收支平衡。")
    require("balance_rule" not in actions or role in roles.SUPERVISION_ROLES[:2], "仅市、区县监管员可获预警规则设置权限。")
    require("stock_detail" not in actions or "stock_funds" in actions, "查看库存资金明细需先授权库存资金汇总。")
    require("stock_export" not in actions or "stock_detail" in actions, "导出库存资金需先授权库存资金明细。")
    require("expense_detail" not in actions or "expenses" in actions, "请先授权资金支出汇总。")
    require("expense_detail" in actions or not {"expense_proof", "expense_export"}.intersection(actions),
            "支出凭证和导出需先授权支出明细。")
    require("fund_detail" not in actions or "funds" in actions, "收入明细需先授权资金收支汇总。")
    require("fund_export" not in actions or "fund_detail" in actions, "导出需先授权收入明细。")
    require("order_export" not in actions or "orders" in actions, "导出前须先授权历史采购订单监管。")
    require("foods" in actions or not {"food_edit", "food_assign", "food_nutrition", "food_review"}.intersection(actions),
            "请先授权食材库查看。")
    require("food_review" not in actions or "food_nutrition" in actions, "新品审核须先取得营养资料维护权限。")
    require(not {"pricing_write", "pricing_review"}.intersection(actions)
            or ("pricing" in actions and role in roles.SUPERVISION_ROLES[:2]),
            "食材定价维护、审核仅适用于已获定价查看权限的市、区县监管员。")
    require("guide_editor" not in actions or ("meal_cost" in actions and role in roles.SUPERVISION_ROLES[:2]),
            "指导价办理仅适用于已获食谱成本授权的市、区县监管员。")
    require("dish_cost" not in actions or "dishes" in actions, "查看菜品参考成本须先授权菜品监管。")
    require("companion" in actions or not {"visit", "meal_media"}.intersection(actions),
            "请先授权陪餐监管，再开通本人预约或查看现场影像。")
    require("leave_reason" not in actions or "leaves" in actions, "查看请假事由须先授权学生请假记录。")
    require("health_proof" not in actions or "workers" in actions, "查看健康证原件须先授权工勤人员监管。")
    schools, _ = board._schools(role, allowed)
    permission(company in schools)
    bound = _boundary(role, geo.locations([company]).get(company))
    require(bound is not None, "市、区县监管账号需要先为学校关联行政区划。")
    doc = frappe.get_doc(ACCESS, key) if old else frappe.new_doc(ACCESS)
    values = ",".join(k for k in ACTIONS if k in actions)
    doc.update(
        dict(access_id=key, subject=user, company=company, assigned_role=role, actions=values, jurisdiction=bound)
    )
    doc.save(ignore_permissions=True)
    _event("修改授权" if old else "新增授权", user, role + " · " + values, company)
    return True


def _has_campus():
    return bool(
        frappe.db.exists("DocType", "Campus")
        and all(
            frappe.get_meta("Campus").has_field(k)
            for k in (
                "company",
                "campus_name",
                "campus_code",
                "is_main_campus",
                "disabled",
                "phone",
                "address_line_1",
            )
        )
    )


@frappe.whitelist(methods=["POST"])
def campus_save(data):
    _locked()
    _manager()
    require(_has_campus(), "当前站点未安装适用的校区模块。")
    data = _object(data)
    require(
        all(
            isinstance(data.get(k), str) and len(data[k]) <= 140
            for k in ("key", "company", "title", "code", "address", "phone", "version")
        )
        and all(isinstance(data.get(k), bool) for k in ("disabled", "main")),
        "请检查校区资料。",
    )
    company = data["company"]
    permission(
        frappe.db.exists("Company", {"name": company, "is_group": 0})
        and not frappe.db.exists(geo.PROFILE, {"company": company, "disabled": 1})
    )
    title, code = data["title"].strip(), data["code"].strip()
    require(
        title and code and not re.search(r"[<>\r\n]", title + code + data["address"] + data["phone"]),
        "请填写有效校区名称和编码。",
    )
    if data["key"]:
        permission(frappe.db.exists("Campus", {"name": data["key"], "company": company}))
        doc = frappe.get_doc("Campus", data["key"])
        require(str(doc.modified) == data["version"] and doc.campus_name == title, "校区名称不可更改，请刷新。")
    else:
        doc = frappe.new_doc("Campus")
        doc.company = company
        doc.campus_name = title
    doc.update(
        dict(
            campus_code=code,
            is_main_campus=int(data["main"]),
            disabled=int(data["disabled"]),
            address_line_1=data["address"],
            phone=data["phone"],
        )
    )
    doc.save(ignore_permissions=True)
    _event("停用校区" if doc.disabled else ("更新校区" if data["key"] else "新增校区"), title, code, company)
    return doc.name


@frappe.whitelist(methods=["GET"])
def today_service(key):
    """Load meal evidence only on demand. Count verified servings, never infer attendance."""
    role, allowed = _actor()
    records, _ = _records(role, allowed)
    row = next((r for r in records if r["key"] == key), None)
    permission(row and row["company"] and "read" in row["rights"])
    company = row["company"]
    _, sites = board._schools(role, {company})
    now = getdate(today())
    if sites:
        scope = dict(company=board._inside([company]), canteen=board._inside(sites))
        board._menus(sites, scope, ("between", [now, now]), now)
    values = [s["actual"] for _, s in sites.values() if s["actual"] is not None]
    return dict(day=now, servings=sum(values) if values else None, reported=len(values), total=len(sites))
