"""A school-level landing page. Do not return worker, student or booking identities."""

from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime

from tongjianyun import business_roles
from tongjianyun.tongjianyun_supervision import (
    companion_calendar as visits,
    directory,
    regional_board as board,
    workforce,
)


def login_home(response, request):
    """Respect explicit redirects and preserve the system administrator landing."""
    if (
        request.method != "POST"
        or request.path not in ("/api/method/login", "/api/v1/method/login")
        or response.status_code != 200
    ):
        return
    data = response.get_json(silent=True)
    if not isinstance(data, dict) or data.get("message") != "Logged In" or data.get("redirect_to"):
        return
    user = frappe.session.user
    if user in ("Administrator", "Guest"):
        return
    assigned = set(frappe.get_roles(user))
    if business_roles.supervision_role(assigned):
        data["home_page"] = "/desk/regional-home"
    elif (assigned.intersection(business_roles.SCHOOL_ROLES)
          and not assigned.intersection((*business_roles.SUPERVISION_ROLES, "System Manager"))
          and (data.get("home_page") or "").strip("/") in {"", "desk", "apps", "suite"}):
        data["home_page"] = "/desk/膳食与食堂"
    else:
        return
    response.set_data(frappe.as_json(data))


def _workforce(companies, now):
    if not companies:
        return {}
    reg = workforce._register(companies, now)
    workers = defaultdict(dict)
    checks = Counter()
    # Use the same most severe certificate status as the workforce register.
    order = ("有效", "即将到期", "未生效", "待核对", "未登记", "已过期")
    for pair in reg["members"]:
        person = workforce._summary(reg, pair, now)
        company = person["company"]
        if company not in companies:
            continue
        employee = person["worker"]
        prior = workers[company].get(employee, "有效")
        workers[company][employee] = max(prior, person["state"], key=order.index)
        if "异常" in (person["morning"], person["noon"]):
            checks[company] += 1
    return {
        co: dict(
            count=len(workers[co]),
            soon=sum(v == "即将到期" for v in workers[co].values()),
            expired=sum(v == "已过期" for v in workers[co].values()),
            checks=checks[co],
        )
        for co in companies
    }


def _visits(companies, sites, day, admin):
    if not companies:
        return {}
    permitted = {k: s for k, (s, _) in sites.items() if s.company in companies}
    data = visits.build(frappe._dict(sites=permitted), day, day)
    _, facts = visits._facts(data)
    results = {co: dict(required=0, done=0, unknown=0, pending=0) for co in companies}
    for (site, when, _), counts in facts.items():
        if site in permitted and when == day:
            row = results[permitted[site].company]
            for key in ("required", "done", "unknown"):
                row[key] += counts[key]
    for r in data.bookings:
        if visits._matches(permitted, r) and getdate(r.meal_date) == day and r.stage == "待审核":
            if not admin or r.applicant != frappe.session.user:
                results[r.company]["pending"] += 1
    return results


def _findings(sites, filters):
    counts = defaultdict(Counter)
    for record in board._rows(board.c.FINDING, dict(filters, docstatus=("<", 2)), "company canteen progress"):
        if board._site(sites, record) is not None:
            counts[record.company]["total"] += 1
            counts[record.company]["closed"] += int(record.progress == "已销项")
    return counts


def _project(school, profile, workers, companions, findings):
    sites = school["sites"]

    def total(field):
        return sum(s[field] for s in sites)

    company = school["name"]
    pending = sum(len(s["findings"]) for s in sites)
    record = profile.get(company)
    return dict(
        company=company,
        title=record["school_name"] if record else company,
        area=record["area_label"] if record else "",
        sites=len(sites),
        students=school.get("students"),
        workers=workers.get(company),
        visits=companions.get(company),
        complete=len(directory.REQUIRED) - len(record["missing"]) if record else None,
        people=sum(s["today_count"] or 0 for s in sites) or None,
        expected=total("expected"),
        closed=total("closed"),
        missing=total("missing"),
        samples=total("meals") - total("sampled"),
        meals=total("meals"),
        pending=pending,
        issues=findings[company]["total"],
        resolved=findings[company]["closed"],
        late=sum(f["late"] for s in sites for f in s["findings"]),
    )


@frappe.whitelist(methods=["GET"])
def overview():
    role, allowed = board._scope()
    now = now_datetime()
    day = now.date()
    first = day - timedelta(days=day.weekday())
    schools, sites = board._schools(role, allowed)
    if schools:
        board._enrollment(schools, day)
    records, _ = directory._records(role, allowed) if schools else ([], {})
    profiles = {r["company"]: r for r in records if r["company"] in schools and not r["disabled"]}

    def authorized(action):
        return {co for co, p in profiles.items() if action in p["rights"]}

    from tongjianyun.tongjianyun_supervision.regional_complaints import home_counts
    complaints = home_counts(authorized("complaints"), sites, day)
    workers = _workforce(authorized("workers"), now)
    admin = role in directory.ADMIN
    companions = _visits(authorized("companion"), sites, day, admin)
    findings = defaultdict(Counter)
    if sites:
        filters = dict(company=board._inside(schools), canteen=board._inside(sites))
        span = ("between", [first, day])
        board._activity(sites, filters, span, day)
        board._menus(sites, filters, span, day)
        findings = _findings(sites, filters)
    return dict(
        role=role,
        admin=admin,
        today=str(day),
        start=str(first),
        fields=len(directory.REQUIRED),
        schools=[dict(_project(s, profiles, workers, companions, findings), complaints=complaints.get(s["name"])) for s in schools.values()],
    )
