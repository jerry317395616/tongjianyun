"""Permission-scoped weekly menus for the meal workspace list."""
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import cint, getdate

from tongjianyun import meal_planning as planning
from tongjianyun.canteen_ops.common import CANTEEN, WEEK
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.meal_adjustments import get_effective_meals


STAGES = ("草稿", "待审核", "已审核", "已取消")
STAGE_FILTERS = {
    "草稿": [["docstatus", "=", 0], ["review_pending", "!=", 1]],
    "待审核": [["docstatus", "=", 0], ["review_pending", "=", 1]],
    "已审核": [["docstatus", "=", 1]],
    "已取消": [["docstatus", "=", 2]],
}


def stage(status, pending):
    if status == 2:
        return "已取消"
    if status == 1:
        return "已审核"
    return "待审核" if pending else "草稿"


def progress(week):
    days = planning._dates(week)
    serving = scheduled_dates(week) if not week.docstatus and not week.meals else None
    first = planning.draft_start(week, serving)
    expected = {(day, slot) for day in days if day >= first for slot in planning.SLOTS}
    rows = get_effective_meals(week) if week.docstatus == 1 else week.meals
    stopped = {(getdate(r.meal_date), r.meal_type) for r in rows if r.service_suspended}
    if serving is not None:
        stopped.update(key for key in expected if key[0] not in serving)
    scheduled = {(getdate(r.meal_date), r.meal_type) for r in rows if r.menu} - stopped
    return len(scheduled & expected), len(stopped & expected), len(expected)


@frappe.whitelist()
def board(filters=None, search="", canteen="", start=None, end=None, status="全部", page=1, limit=8):
    frappe.has_permission(WEEK, "read", throw=True)
    native = frappe.parse_json(filters) if filters else []
    allowed = set(get_permitted_fields(WEEK)) | {"name", "creation", "modified", "owner", "docstatus"}
    if not isinstance(native, list) or any(not isinstance(f, list) or len(f) != 4 or f[0] != WEEK
                                           or f[1] not in allowed for f in native):
        frappe.throw("请使用周食谱列表的筛选条件。")
    if status not in ("全部", *STAGES) or (start and end and getdate(start) > getdate(end)):
        frappe.throw("请核对周食谱状态和起止日期。")
    scope = list(native)
    if canteen:
        scope.append([WEEK, "custom_tjy_canteen", "=", canteen])
    for op, value in ((">=", start), ("<=", end)):
        if value:
            scope.append([WEEK, "week_start", op, getdate(value)])
    search = (search or "").strip()
    match = {key: ["like", f"%{search}%"] for key in ("title", "name")} if search else None
    counts = dict.fromkeys(STAGES, 0)
    for row in frappe.get_list(WEEK, filters=scope, or_filters=match,
                              fields=["docstatus", "review_pending", {"COUNT": "name", "as": "qty"}],
                              group_by="docstatus, review_pending", order_by="", limit_page_length=0):
        counts[stage(row.docstatus, row.review_pending)] += row.qty
    counts["全部"] = sum(counts.values())
    total = counts[status]
    limit = cint(limit) if cint(limit) in (8, 20, 50) else 8
    pages = max(1, (total + limit - 1) // limit)
    page = max(1, min(cint(page), pages))
    scope.extend([WEEK, *f] for f in STAGE_FILTERS.get(status, []))
    items = frappe.get_list(WEEK, filters=scope, or_filters=match, pluck="name",
                            limit_start=(page - 1) * limit, limit_page_length=limit,
                            order_by="week_start desc, modified desc, name asc")
    sites = frappe.get_list(CANTEEN, fields=["name", "canteen_name", "company"], order_by="canteen_name asc",
                            limit_page_length=0) if frappe.has_permission(CANTEEN, "read") else []
    titles = {row.name: row.canteen_name for row in sites}
    rows = []
    for name in items:
        week = frappe.get_doc(WEEK, name)
        scheduled, stopped, slots = progress(week)
        state = stage(week.docstatus, week.review_pending)
        rows.append(dict(name=name, title=week.title or name, start=week.week_start, end=week.week_end,
                         canteen=titles.get(week.custom_tjy_canteen) or week.custom_tjy_canteen,
                         status=state, done=scheduled + stopped, slots=slots, modified=week.modified,
                         scheduled=scheduled, stopped=stopped,
                         editable=state == "草稿" and week.has_permission("write")))
    return dict(rows=rows, sites=sites, counts=counts, total=total, page=page, pages=pages)
