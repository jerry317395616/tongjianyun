"""Warning policy authorization, allowed school audiences and versioned bulk editing."""

import json
from collections import defaultdict

import frappe
from frappe.utils import today

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    geography,
    regional_board as board,
)
from tongjianyun.tongjianyun_supervision.school_ledgers import digest

RULE = "Tongjianyun Warning Rule"
EVENT = "Tongjianyun Warning Event"
LOG = "Tongjianyun Warning Dispatch"
KINDS = {
    "health": ("健康证到期", "workers"),
    "license": ("食堂证照到期", "ledgers"),
    "vendor": ("供应商资质到期", "vendor_cert"),
    "admission": ("供应商准入到期", "admissions"),
    "expiry": ("食材批次效期", "stock_detail"),
    "stock": ("库存缺口与损耗", "stock_detail"),
    "safety": ("食品安全与留样", "ledgers"),
    "ledger": ("台账完整性", "ledgers"),
    "person": ("人员晨午检", "workers"),
    "order": ("配送与供应商履约", "orders"),
    "price": ("采购价格异常", "orders", "meal_cost"),
    "receipt": ("验收异常", "receipts"),
    "menu": ("食谱与营养", "meal_cost"),
    "fund": ("经费收支异常", "meal_balance"),
    "settlement": ("线上结算异常", "settle_detail"),
    "alarm": ("AI 违规报警", "alarms"),
    "device": ("监控设备离线", "video"),
    "complaint": ("投诉办理逾期", "complaints"),
    "rectify": ("整改及复核逾期", "ledgers"),
}
LEGACY = {"health", "vendor", "license", "expiry"}
EXPIRY = LEGACY | {"admission"}
MODES = ("继承", "自定义", "关闭")
FIELDS = "name company kind mode config delegated modified effective_on"
STAFF = {
    roles.DIRECTOR,
    roles.SAFETY,
    roles.HEALTH,
    roles.STOCK,
    roles.BUYER,
    roles.RECEIVER,
    roles.FINANCE,
    roles.KITCHEN,
    roles.OFFICE,
    roles.CASHIER,
}
BASE = dict(first=0, second=-1, repeat=0, escalate=0, manager=True, roles=[], users=[])


def permitted(kind, rights):
    return (
        kind in KINDS and "warnings" in rights and set(KINDS[kind][1:]) <= set(rights)
    )


def local():
    from tongjianyun.tongjianyun_supervision import menu_access

    user = frappe.session.user
    if user == "Guest" or not frappe.db.table_exists(RULE):
        return {}
    assigned = set(frappe.get_roles(user))
    admin = user == "Administrator" or roles.is_app_admin(user)
    if not admin and (
        roles.DIRECTOR not in assigned
        or assigned.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES))
        or c.allowed_values(c.CANTEEN, user)
    ):
        return {}
    role, allowed = directory._actor()
    denied, _ = menu_access.restrictions()
    rows, _ = directory._records(role, allowed)
    delegated = defaultdict(set)
    for d in board._rows(RULE, dict(delegated=1), "company kind"):
        delegated[d.company].add(d.kind)
    return {
        r["company"]: dict(
            id=r["company"],
            title=r["school_name"],
            area=r["area_label"],
            rights=set(directory.ACTIONS),
            kinds=delegated[r["company"]],
        )
        for r in rows
        if r["company"]
        and not r["disabled"]
        and r["company"] in delegated
        and r["company"] not in denied.get("Page:school-warnings", set())
    }


def schools(local_only=False):
    if local_only:
        result = local()
        c.permission(result, "尚未向本校开放预警规则调整。")
    else:
        role, allowed = board._scope()
        rows, _ = directory._records(role, allowed)
        result = {
            r["company"]: dict(
                id=r["company"],
                title=r["school_name"],
                area=r["area_label"] or "未划区",
                rights=set(r["rights"]),
                kinds={k for k in KINDS if permitted(k, r["rights"])},
            )
            for r in rows
            if r["company"] and not r["disabled"] and "warnings" in r["rights"]
        }
        c.permission(
            result or role in directory.ADMIN, "请联系管理员按学校开通预警监管。"
        )
    return result


def attach(selected):
    if not selected:
        return
    for s in selected.values():
        s.update(sites={}, info={}, compare=True, export=False)
    for company in board._rows(
        "Company", {"name": board._inside(selected)}, "name default_currency"
    ):
        selected[company.name]["currency"] = company.default_currency
    for site in board._rows(
        c.CANTEEN,
        dict(company=board._inside(selected), disabled=0),
        "name company canteen_name manager service_mode raw_warehouse kitchen_warehouse quarantine_warehouse",
    ):
        if site.company in selected:
            s = selected[site.company]
            s["sites"][site.name] = site.canteen_name or site.name
            s["info"][site.name] = site


def load(companies):
    if not companies:
        return {}
    return {
        (r.company, r.kind): r
        for r in board._rows(RULE, dict(company=board._inside(companies)), FIELDS)
        if r.company in companies and r.kind in KINDS
    }


def config(doc):
    return json.loads(doc.config) if doc and doc.mode == "自定义" else dict(BASE)


def staff(company):
    ids = set(
        frappe.get_all(
            "User Permission",
            filters={
                "allow": "Company",
                "for_value": company,
                "apply_to_all_doctypes": 1,
            },
            pluck="user",
        )
    )
    if not ids:
        return {}
    result = {}
    for r in board._rows(
        "User",
        dict(name=board._inside(ids), enabled=1, user_type="System User"),
        "name full_name",
    ):
        if r.name in ("Administrator", "Guest"):
            continue
        duties = set(frappe.get_roles(r.name))
        if not duties.intersection(STAFF) or duties.intersection(
            (*roles.SUPERVISION_ROLES, *roles.PORTAL_ROLES)
        ):
            continue
        result[digest(company, r.name)] = dict(
            id=r.name,
            label=r.full_name or "本校用户",
            roles=sorted(duties & STAFF),
            sites=c.allowed_values(c.CANTEEN, r.name),
        )
    return result


def supervisors(company, kind):
    location = geography.locations([company]).get(company)
    users = set()
    for r in board._rows(
        directory.ACCESS,
        dict(company=company),
        "subject assigned_role jurisdiction actions",
    ):
        if r.assigned_role not in roles.SUPERVISION_ROLES[:2] or not permitted(
            kind, directory._rights(r.assigned_role, r, location)
        ):
            continue
        try:
            role, allowed = board._scope(r.subject)
            if role == r.assigned_role and company in (allowed or ()):
                if company in board._schools(role, allowed)[0]:
                    users.add(r.subject)
        except frappe.PermissionError:
            continue
    return users


def validate(kind, value, candidates):
    c.require(isinstance(value, dict), "请核对配置。")
    out = {}
    for k, low, high in [
        ("first", 0, 366),
        ("second", -1, 365),
        ("repeat", 0, 90),
        ("escalate", 0, 90),
    ]:
        n = value.get(k, BASE[k])
        c.require(type(n) is int and low <= n <= high, "请核对提醒天数。")
        out[k] = n
    c.require(out["second"] < out["first"], "二次提醒应更接近到期日。")
    c.require(
        kind in EXPIRY or (not out["first"] and out["second"] == -1),
        "异常事件按发现日提醒。",
    )
    out["manager"] = value.get("manager") is True
    for k, options in [("roles", STAFF), ("users", candidates)]:
        vals = value.get(k, [])
        c.require(
            isinstance(vals, list)
            and len(vals) <= 25
            and all(isinstance(v, str) and v in options for v in vals),
            "请选择有效的本校接收人和岗位。",
        )
        out[k] = sorted(set(vals))
    c.require(
        out["manager"] or out["roles"] or out["users"], "请至少选择一个接收对象。"
    )
    return out


def version(doc):
    return str(doc.modified) if doc else ""


def preview(company, kind, is_local):
    options = schools(is_local)
    s = options.get(company)
    c.permission(s and kind in s["kinds"] and "warn_edit" in s["rights"])
    docs = load(options)
    d = docs.get((company, kind))
    c.permission(not is_local or (d and d.delegated))
    return dict(
        mode=d.mode if d else "继承",
        settings=config(d),
        delegated=bool(d and d.delegated),
        users=[
            [token, u["label"] + " · " + " / ".join(u["roles"])]
            for token, u in staff(company).items()
        ],
        roles=sorted(STAFF),
        expiry=kind in EXPIRY,
        targets=[
            dict(company=co, title=v["title"], version=version(docs.get((co, kind))))
            for co, v in options.items()
            if (co == company or not is_local)
            and kind in v["kinds"]
            and "warn_edit" in v["rights"]
        ],
    )


def write(data, is_local):
    raw = frappe.parse_json(data) if isinstance(data, str) else data
    c.require(isinstance(raw, dict), "未提供预警规则。")
    payload = frappe._dict(raw)
    k = payload.kind
    targets = payload.targets
    c.require(
        isinstance(k, str)
        and k in KINDS
        and payload.mode in MODES
        and isinstance(targets, dict)
        and 1 <= len(targets) <= 100,
        "请选择学校及有效的规则。",
    )
    directory._locked()
    options = schools(is_local)
    c.permission(
        all(
            co in options
            and k in options[co]["kinds"]
            and "warn_edit" in options[co]["rights"]
            for co in targets
        )
    )
    c.permission(not is_local or len(targets) == 1)
    docs = load(targets)
    for co, expected in targets.items():
        old = docs.get((co, k))
        c.require(expected == version(old), "预警规则已调整，请刷新后重新核对。")
        c.permission(not is_local or (old and old.delegated))
        cfg = (
            validate(k, payload.settings, staff(co) if len(targets) == 1 else {})
            if payload.mode == "自定义"
            else {}
        )
        if is_local:
            c.permission(
                (cfg.get("escalate") or 0) == config(old)["escalate"],
                "升级提醒周期由监管端设置。",
            )
        row = (
            frappe.get_doc(RULE, old.name, for_update=True)
            if old
            else frappe.new_doc(RULE)
        )
        row.update(
            dict(
                company=co,
                kind=k,
                record_key=digest(co, k),
                mode=payload.mode,
                config=json.dumps(cfg, ensure_ascii=False),
                delegated=1 if is_local else int(payload.delegated is True),
                effective_on=today(),
            )
        )
        row.save(ignore_permissions=True)
        directory._event(
            "学校调整预警" if is_local else "监管配置预警",
            KINDS[k][0],
            f"{old.mode if old else '继承'} → {payload.mode}，本校调整{'已开放' if row.delegated else '未开放'}",
            co,
        )
    return len(targets)


def policies(s, now):
    return {key: c.active_policy(key, now, required=False) for key in s["sites"]}


def threshold(kind, policy, doc):
    if doc and doc.mode == "自定义":
        return config(doc)["first"]
    if kind == "admission":
        return 30
    if kind == "expiry":
        return int(policy.stock_warning_days or 0) if policy else 7
    return int(policy.credential_warning_days or 0) if policy else 30


def credential(r):
    return {"从业人员": "health", "供应商": "vendor"}.get(r.subject_kind, "license")
