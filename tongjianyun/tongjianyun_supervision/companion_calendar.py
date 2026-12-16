"""Per-school meal evidence for companion visits. No generic document access is delegated."""

from collections import Counter, defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import cint, getdate

from tongjianyun import business_admin, business_roles as roles, meal_adjustments
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.meal_planning import SLOTS
from tongjianyun.tongjianyun_supervision import directory, menu_access, regional_board as board, school_menus

BOOKING = "Tongjianyun Companion Booking"
QUOTA = "Tongjianyun Companion Slot"
HELD = ("待审核", "已通过", "已签到", "已评价")
REGION = "regional-companions"
SCHOOL = "meal-companion-booking"
FAMILY = "meal_parent"
FIELDS = "name company canteen meal_type meal_date"


def _rows(dt, filters, fields):
    return board._rows(dt, filters, fields)


def key(*parts):
    return school_menus._key("companion", *map(str, parts))


def parse_day(value):
    if not value:
        return getdate()
    try:
        day = date.fromisoformat(value)
    except (ValueError, TypeError):
        frappe.throw("请选择有效日期。")
    require(1900 <= day.year <= 2100, "请选择有效日期。")
    return day


def _profile(mode):
    user = frappe.session.user
    permission(user and user != "Guest")
    assigned = set(frappe.get_roles(user))
    admin = user == "Administrator" or roles.is_app_admin(user)
    profile = frappe._dict(
        user=user, mode=mode, manager=False, inspect=False, identity="", media=set(), visit=set()
    )
    if mode == FAMILY:
        from tongjianyun.www.meal_parent import guardian_links

        permission(
            roles.PARENT in assigned
            and not assigned.intersection((*roles.SCHOOL_ROLES, *roles.SUPERVISION_ROLES, roles.SUPPLIER))
        )
        schools = {row.company: row.company for row in guardian_links(account=user)}
        profile.identity = "家长"
        profile.visit = set(schools)
    elif mode == REGION:
        role, allowed = directory._actor()
        permission(role in directory.ADMIN or role in roles.SUPERVISION_ROLES)
        rows, _ = directory._records(role, allowed)
        permitted = [r for r in rows if r["company"] and not r["disabled"] and "companion" in r["rights"]]
        permission(permitted or admin, "请联系管理员逐校授权陪餐监管。")
        schools = {r["company"]: r["school_name"] for r in permitted}
        profile.media = {r["company"] for r in permitted if "meal_media" in r["rights"]}
        profile.visit = {r["company"] for r in permitted if "visit" in r["rights"]}
        profile.manager = admin
        profile.inspect = True
        profile.identity = "童健云管理员" if admin else "监管人员"
    else:
        permission(
            mode == SCHOOL
            and (
                admin
                or (
                    assigned.intersection(roles.SCHOOL_ROLES)
                    and not assigned.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES))
                )
            )
        )
        permission(not menu_access.unavailable("Page:" + SCHOOL), "学校未开放陪餐预约。")
        companies = (
            business_admin.allowed_companies(user)
            if not admin
            else set(frappe.get_all("Company", filters={"is_group": 0}, pluck="name"))
        )
        hidden = menu_access.restrictions(user)[0].get("DocType:" + c.COMPANION, set())
        schools = {co: co for co in companies - hidden}
        profile.manager = admin or roles.DIRECTOR in assigned
        profile.inspect = profile.manager or bool(
            assigned.intersection((roles.HEALTH, roles.SAFETY)) and frappe.has_permission(c.COMPANION, "read")
        )
        profile.identity = "童健云管理员" if admin else ("园务负责人" if profile.manager else "教职工")
        profile.visit = set(schools)
        if profile.inspect:
            profile.media = set(schools)
    profile.schools = schools
    return profile


def scope(mode, site=None):
    actor = _profile(mode)
    permitted = c.allowed_values(c.CANTEEN) if mode == SCHOOL and actor.user != "Administrator" else set()
    sites = (
        {
            r.name: r
            for r in _rows(
                c.CANTEEN,
                {"company": ["in", list(actor.schools)], "disabled": 0},
                "name canteen_name company service_mode raw_warehouse kitchen_warehouse",
            )
            if r.company in actor.schools and (not permitted or r.name in permitted)
        }
        if actor.schools
        else {}
    )
    if site is not None:
        permission(isinstance(site, str) and site in sites, "您无权查看此食堂。")
    actor.sites = sites
    return actor


def _matches(sites, row):
    return row.canteen in sites and sites[row.canteen].company == row.company


def _slot(row):
    return row.canteen, getdate(row.meal_date), row.meal_type


def _meals(sites, first, last):
    """Approved kitchen menus, valid public menus and the independently confirmed services."""
    plans = {}
    sources = defaultdict(list)
    weeks = {}
    published = {}
    span = ["between", [first - timedelta(days=first.weekday()), last]]
    companies = ["in", list({s.company for s in sites.values()})]
    pairs = {k: (s, None) for k, s in sites.items()}
    for w in _rows(
        c.WEEK,
        dict(company=companies, week_start=span, docstatus=1),
        "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
    ):
        site = board._menu_site(w, pairs)
        if not site or sites[site].service_mode == "园外供餐":
            continue
        week = frappe.get_doc(c.WEEK, w.name)
        weeks[w.name] = site
        for meal in meal_adjustments._effective_meals_from_doc(week):
            day = getdate(meal.meal_date)
            if (
                first <= day <= last
                and not meal.service_suspended
                and meal.production_plan
                and meal.meal_type in SLOTS
                and meal.planned_headcount > 0
            ):
                plans[site, day, meal.meal_type] = frappe._dict(menu=meal.menu, week=w.name, public="")
    filters = dict(company=companies, canteen=["in", list(sites)], docstatus=1)
    for pub in _rows(
        ops.PUBLIC, dict(filters, week_start=span), "name company canteen meal_week public_key public_menu"
    ):
        if not _matches(sites, pub) or not pub.public_key:
            continue
        for row in frappe.parse_json(pub.public_menu or "[]"):
            if row.get("stopped") or not row.get("date") or row.get("slot") not in SLOTS or not row.get("menu"):
                continue
            day = getdate(row["date"])
            if not first <= day <= last:
                continue
            anchor = pub.canteen, day, row["slot"]
            if pub.meal_week:
                if anchor not in plans or plans[anchor].week != pub.meal_week:
                    continue
            elif sites[pub.canteen].service_mode == "园外供餐":
                plans[anchor] = frappe._dict(menu=row["menu"], week="", public="")
            else:
                continue
            plans[anchor].public = row["menu"]
            published[pub.name, anchor] = True
    if weeks:
        days = _rows(
            c.DAY,
            dict(
                company=companies,
                meal_week=["in", list(weeks)],
                meal_date=["between", [first, last]],
                docstatus=["<", 2],
            ),
            "name meal_week company meal_date",
        )
        indexed = {
            d.name: d for d in days if d.meal_week in weeks and sites[weeks[d.meal_week]].company == d.company
        }
        if indexed:
            for r in _rows(
                "Meal Kitchen Meal",
                dict(
                    parenttype=c.DAY,
                    parentfield="meals",
                    parent=["in", list(indexed)],
                    actual_confirmed=1,
                    actual_headcount=[">", 0],
                ),
                "parent meal_type",
            ):
                d = indexed[r.parent]
                anchor = weeks[d.meal_week], getdate(d.meal_date), r.meal_type
                if anchor in plans and plans[anchor].week == d.meal_week:
                    sources[anchor].append((c.DAY, d.name))
    for r in _rows(
        ops.DELIVERY,
        dict(filters, service_date=["between", [first, last]], result="接收"),
        "name company canteen service_date meal_type publication served_at portions",
    ):
        anchor = r.canteen, getdate(r.service_date), r.meal_type
        if _matches(sites, r) and r.served_at and cint(r.portions) > 0 and (r.publication, anchor) in published:
            sources[anchor].append((ops.DELIVERY, r.name))
    return plans, sources


def _policy(policies, site, day):
    active = [r for r in policies[site] if getdate(r.from_date) <= day <= getdate(r.to_date)]
    return bool(active[0].companion_required) if len(active) == 1 else None


def build(actor, first, last):
    sites = actor.sites
    data = frappe._dict(
        plans={}, sources=defaultdict(list), bookings=[], slots={}, records=[], policies=defaultdict(list)
    )
    if not sites:
        return data
    data.plans, data.sources = _meals(sites, first, last)
    base = dict(company=["in", list({s.company for s in sites.values()})], canteen=["in", list(sites)])
    for r in _rows(
        c.POLICY,
        dict(base, docstatus=1, from_date=["<=", last], to_date=[">=", first]),
        "company canteen from_date to_date companion_required",
    ):
        if _matches(sites, r):
            data.policies[r.canteen].append(r)
    period = dict(base, meal_date=["between", [first, last]])
    data.slots = {
        _slot(r): r
        for r in _rows(QUOTA, period, FIELDS + " capacity allow_parent modified")
        if _matches(sites, r)
    }
    data.bookings = [
        r
        for r in _rows(
            BOOKING,
            period,
            FIELDS
            + " applicant identity stage reviewed_at checked_at cancelled_at creation modified companion_record",
        )
        if _matches(sites, r)
    ]
    data.records = [
        r
        for r in _rows(
            c.COMPANION,
            dict(period, docstatus=1, attested=1),
            FIELDS + " companion attended_at evaluation meal_day external_handover",
        )
        if _matches(sites, r)
    ]
    return data


def state(row, today, completed):
    if (row.applicant, _slot(row)) in completed and row.stage in ("已签到", "已评价"):
        return "已完成"
    if row.stage == "已评价":
        return "评价已撤销"
    if getdate(row.meal_date) < today:
        return {"待审核": "已过期", "已通过": "未到场", "已签到": "未评价"}.get(row.stage, row.stage)
    return row.stage


def source_of(record):
    if bool(record.meal_day) == bool(record.external_handover):
        return None
    return (c.DAY, record.meal_day) if record.meal_day else (ops.DELIVERY, record.external_handover)


def counts(data):
    return Counter(_slot(r) for r in data.bookings if r.stage in HELD)


def available(actor, anchor, plan, slot):
    site, day, _ = anchor
    if not plan or day < getdate() or actor.sites[site].company not in actor.visit:
        return False
    if actor.mode == FAMILY and (not plan.public or not slot or not slot.allow_parent):
        return False
    return bool(slot and cint(slot.capacity) > 0)


def _facts(data):
    completed = {(r.companion, _slot(r)) for r in data.records}
    evidence = {(_slot(r), source_of(r)) for r in data.records}
    summary = defaultdict(Counter)
    for anchor, sources in data.sources.items():
        site, day, _ = anchor
        required = _policy(data.policies, site, day)
        for source in set(sources):
            row = summary[anchor]
            row["served"] += 1
            if required is None:
                row["unknown"] += 1
            if required:
                row["required"] += 1
                row["done"] += int((anchor, source) in evidence)
    return completed, summary


def _findings(records):
    grouped = defaultdict(list)
    if records:
        names = {r.name: r for r in records}
        for r in _rows(
            c.FINDING,
            {"source_type": c.COMPANION, "source": ["in", list(names)], "docstatus": ["<", 2]},
            "company canteen source progress due_date",
        ):
            orig = names.get(r.source)
            if orig and orig.company == r.company and orig.canteen == r.canteen:
                grouped[r.source].append(dict(status=r.progress, due=str(r.due_date or "")))
    return grouped


def _people(users):
    return (
        {
            u.name: u.full_name or "已登记人员"
            for u in _rows("User", {"name": ["in", list(users)]}, "name full_name")
        }
        if users
        else {}
    )


def anchor_info(anchor):
    site, day, meal = anchor
    return dict(site=site, day=str(day), meal=meal)


def source_options(data, anchor):
    return [
        dict(id=key(dt, ref), title="厨房执行单" if dt == c.DAY else "到园交接单 " + ref)
        for dt, ref in data.sources[anchor]
    ]


def project(actor, data, first, last):
    today = getdate()
    occupied = counts(data)
    completed, facts = _facts(data)
    bookings = [r for r in data.bookings if actor.inspect or r.applicant == actor.user]
    records = [r for r in data.records if actor.inspect or r.companion == actor.user]
    people = _people({r.companion for r in records} | {r.applicant for r in bookings})
    identities = {(_slot(r), r.applicant): r.identity for r in bookings if r.stage in HELD}
    findings = _findings(records) if actor.inspect else {}
    calendar = []
    for anchor, plan in sorted(data.plans.items()):
        site, day, meal = anchor
        limit = data.slots.get(anchor)
        bookable = available(actor, anchor, plan, limit)
        if not actor.inspect and not bookable:
            continue
        capacity = cint(limit.capacity) if limit else 0
        calendar.append(
            dict(
                **anchor_info(anchor),
                menu=plan.public if actor.mode == FAMILY else plan.menu,
                capacity=capacity,
                used=occupied[anchor],
                parents=bool(limit and limit.allow_parent),
                published=bool(plan.public),
                bookable=bookable and occupied[anchor] < capacity,
                version=str(limit.modified) if limit else "",
            )
        )
    requests = []
    for r in bookings:
        anchor = _slot(r)
        own = r.applicant == actor.user
        status = state(r, today, completed)
        current = anchor[1] == today
        requests.append(
            dict(
                **anchor_info(anchor),
                id=r.name,
                title=people.get(r.applicant, "已登记人员"),
                identity=r.identity,
                own=own,
                status=status,
                version=str(r.modified),
                created=str(r.creation),
                reviewed=str(r.reviewed_at or ""),
                checked=str(r.checked_at or ""),
                cancelled=str(r.cancelled_at or ""),
                review=actor.manager and not own and status == "待审核",
                cancel=own and status in ("待审核", "已通过"),
                code=actor.manager and not own and current and status == "已通过",
                signin=own and current and status == "已通过",
                evaluate=own and current and status in ("已签到", "评价已撤销"),
                sources=source_options(data, anchor)
                if own and current and status in ("已签到", "评价已撤销")
                else [],
            )
        )
    details = []
    for r in records:
        issues = findings.get(r.name, [])
        details.append(
            dict(
                **anchor_info(_slot(r)),
                id=key("record", r.name),
                title=people.get(r.companion, "已登记人员"),
                identity=identities.get((_slot(r), r.companion), "校内登记"),
                time=str(r.attended_at),
                evaluation=r.evaluation,
                own=r.companion == actor.user,
                findings=issues,
                unresolved=r.evaluation != "满意"
                and (not issues or any(f["status"] != "已销项" for f in issues)),
            )
        )
    analysis = []
    if actor.inspect:
        for anchor in sorted(set(facts) | set(data.plans)):
            f = facts[anchor]
            analysis.append(
                dict(
                    **anchor_info(anchor),
                    served=f["served"],
                    required=f["required"],
                    done=f["done"],
                    missing=f["required"] - f["done"],
                    unknown=f["unknown"],
                )
            )
    return dict(
        first=str(first),
        last=str(last),
        today=str(today),
        manager=actor.manager,
        inspect=actor.inspect,
        visit=bool(actor.visit),
        identity=actor.identity,
        schools=actor.schools,
        sites=[
            dict(id=s.name, company=s.company, title=s.canteen_name or s.name) for s in actor.sites.values()
        ],
        calendar=calendar,
        bookings=requests,
        records=details,
        analysis=analysis,
    )
