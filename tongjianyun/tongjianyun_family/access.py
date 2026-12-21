"""Every operation resolves current enrollment or a staff school grant."""

from datetime import date
import json
import frappe
from frappe.utils import getdate, now_datetime
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import geography, menu_access
from tongjianyun.tongjianyun_cockpit.access import text, encode

DT = "Tongjianyun Family Release"
PAGE = "Page:family-publishing"
STAFF = (r.SAFETY, r.HEALTH, r.BUYER, r.RECEIVER, r.KITCHEN, r.FINANCE, r.ACADEMIC)
SAFE = [r.SAFETY, r.HEALTH]
BUY = [r.BUYER, r.RECEIVER]
TYPES = {
    "nutrition": ("菜品营养分析", SAFE, "Report:Weekly Recipe Nutrition Analysis"),
    "counts": ("就餐与陪餐人数", SAFE + [r.KITCHEN], "DocType:" + c.COMPANION),
    "cost": ("就餐成本", [r.FINANCE], "Report:Tongjianyun Canteen Operations Report"),
    "check": ("每日晨检", SAFE, "DocType:" + c.CREDENTIAL),
    "clean": ("洗消记录", SAFE, "Page:school-ledgers"),
    "food": ("每日晒饭", SAFE + [r.KITCHEN], "Page:school-ledgers"),
    "samples": ("食品留样", SAFE + [r.KITCHEN], "DocType:" + c.SAMPLE),
    "visits": ("陪餐记录", SAFE, "DocType:" + c.COMPANION),
    "buy": ("阳光采购", BUY, "DocType:Purchase Order"),
    "receipt": ("收货与验收", BUY, "DocType:Purchase Receipt"),
    "market": ("市场参考价", BUY, "Page:school-meal-reference"),
    "guide": ("教育局指导价", BUY, "Page:school-meal-reference"),
    "cert": ("供应商与健康资质", SAFE + BUY, "DocType:" + c.CREDENTIAL),
    "live": ("明厨亮灶", SAFE, "Page:canteen-cockpit"),
    "env": ("厨房环境", SAFE, "Page:canteen-cockpit"),
    "child": ("学生营养餐", [r.ACADEMIC], "DocType:Student"),
    "committee": ("家委会成员", [], ""),
    "notice": ("学校通知", SAFE, ""),
}
RANGE = {"committee", "child", "notice", "live", "env", "market", "guide"}


def day(value):
    try:
        return date.fromisoformat(text(value, 10, True))
    except ValueError:
        frappe.throw("请选择有效日期")


def staff_allowed(ctx):
    return school.can(ctx, STAFF, PAGE)


def managed():
    roles, admin = school.identity()
    if not (admin or roles.intersection(STAFF + (r.DIRECTOR,))):
        return {}
    hidden = menu_access.restrictions()[0].get(PAGE, ())
    return {co: v for co, v in school.schools().items() if v and co not in hidden}


def allowed(ctx):
    extra = {
        "cost": ["DocType:" + c.WEEK],
        "check": ["Page:school-ledgers"],
        "buy": ["DocType:Purchase Receipt"],
        "receipt": ["DocType:Purchase Order", "DocType:" + c.RECEIVING],
        "cert": ["DocType:Supplier"],
        "counts": ["DocType:" + c.DAY],
        "child": ["DocType:Student Batch Name"],
    }
    return {
        k: title
        for k, (title, jobs, policy) in TYPES.items()
        if school.can(ctx, jobs, PAGE, policy, *extra.get(k, []))
    }


def staff(company, canteen, kind=None):
    ctx = school.context(company, canteen)
    c.permission(staff_allowed(ctx))
    ctx.kinds = allowed(ctx)
    ctx.manager = ctx.admin or r.DIRECTOR in ctx.roles
    if kind is not None:
        c.permission(isinstance(kind, str) and kind in ctx.kinds)
    return ctx


def pupils(co, account=None):
    # Staff can pick an enrolled student. Families only see their own current links.
    return frappe.db.sql(
        """
        SELECT DISTINCT s.name, s.student_name, b.name AS batch, b.batch_name,
            g.user AS account,g.guardian_name
        FROM `tabStudent` s
        JOIN `tabStudent Batch Name` b ON b.name=s.custom_student_batch
        JOIN `tabStudent Guardian` sg ON sg.parent=s.name AND sg.parenttype='Student' AND sg.parentfield='guardians'
        JOIN `tabGuardian` g ON g.name=sg.guardian
        JOIN `tabUser` u ON u.name=g.user AND u.enabled=1 AND u.user_type='Website User'
        JOIN `tabHas Role` h ON h.parent=u.name AND h.parenttype='User' AND h.role=%(role)s
        WHERE b.company=%(co)s AND b.disabled=0 AND s.enabled=1
          AND (b.start_date IS NULL OR b.start_date <= %(today)s)
          AND (b.end_date IS NULL OR b.end_date >= %(today)s)
          AND (%(account)s IS NULL OR g.user=%(account)s)
        ORDER BY b.name,s.name
    """,
        dict(co=co, today=getdate(), account=account, role=r.PARENT),
        as_dict=True,
    )


def family_sites():
    from tongjianyun.tongjianyun_supervision import companion_calendar as calendar

    actor = calendar.scope(calendar.FAMILY)
    denied = set(
        frappe.get_all(geography.PROFILE, filters={"disabled": 1}, pluck="company")
    )
    only = c.allowed_values(c.CANTEEN)
    return {
        k: v
        for k, v in actor.sites.items()
        if v.company not in denied and (not only or k in only)
    }


def family(site):
    c.permission(isinstance(site, str))
    kitchen = family_sites().get(site)
    c.permission(kitchen, "请核对家长账号和在读班级关联")
    co = kitchen.company
    user = frappe.session.user
    children = {p.name: p for p in pupils(co, user)}
    c.permission(bool(children))
    today = getdate()
    filters = dict(company=co, canteen=site)
    member = frappe.db.exists(
        DT,
        dict(
            filters,
            kind="committee",
            stage="已发布",
            subject=user,
            day=("<=", today),
            until=(">=", today),
        ),
    )
    return frappe._dict(
        co=co,
        id=site,
        site=kitchen,
        filters=filters,
        user=user,
        children=children,
        today=today,
        now=now_datetime(),
        member=bool(member),
    )


def visible(ctx, row, when):
    if (
        row.company != ctx.co
        or row.canteen != ctx.id
        or row.stage != "已发布"
        or row.kind not in TYPES
        or row.kind == "committee"
    ):
        return False
    if not getdate(row.day) <= when <= getdate(row.until):
        return False
    if row.kind == "child":
        return row.audience == "本人监护人" and row.subject in ctx.children
    return row.audience == "本校家长" or (row.audience == "家委会" and ctx.member)


def get(ctx, key, lock=False):
    key = text(key, 140, True)
    c.permission(frappe.db.exists(DT, dict(ctx.filters, name=key)))
    doc = frappe.get_doc(DT, key, for_update=lock)
    c.permission(doc.company == ctx.co and doc.canteen == ctx.id)
    return doc


def log(doc, action, note=""):
    logs = json.loads(doc.history or "[]")
    logs.append(
        dict(
            at=str(now_datetime())[:19],
            user=frappe.session.user,
            action=action,
            note=note,
        )
    )
    doc.history = encode(logs)
