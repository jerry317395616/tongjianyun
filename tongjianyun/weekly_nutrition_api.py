"""Read the current authorized week and its verified recipe snapshots."""
from datetime import date

import frappe
from frappe.desk.query_report import get_report_doc

from tongjianyun.report_sources import load_source


def _authorize():
    if frappe.session.user == "Guest":
        frappe.throw("请先登录。", frappe.AuthenticationError)
    get_report_doc("Weekly Recipe Nutrition Analysis")


def _authorized_source(week_start=None, week_name=None, plan_batch=None):
    _authorize()
    if week_start:
        try:
            start = date.fromisoformat(week_start)
            if start.isoformat() != week_start or start.weekday() != 0:
                raise ValueError
        except (ValueError, TypeError):
            frappe.throw("请选择有效的星期一作为周开始日期。")
    if week_name and plan_batch:
        frappe.throw("请选择周食谱或生产计划批次中的一种。")
    for value in (week_name, plan_batch):
        if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > 140 or any(ord(c) < 32 for c in value)):
            frappe.throw("食谱选择无效。")
    source = load_source({"week_start": week_start, "week_name": week_name, "plan_batch": plan_batch})
    if week_start and source["dates"][0] != week_start:
        frappe.throw("食谱与所选周开始日期不一致。")
    return source


@frappe.whitelist(methods=["POST"])
def flow_preview(week_start=None, week_name=None, plan_batch=None):
    """Resolve the authorized report source before offering a local Flow preview."""
    from tongjianyun.canteen_ops import common as c, flow_assistant

    source = _authorized_source(week_start, week_name, plan_batch)
    name = source["source"].get("week_name")
    c.require(name and (not week_name or name == week_name), "请先选择有明确周食谱的记录。")
    week = c.linked(c.WEEK, name)
    canteen = week.custom_tjy_canteen
    c.require(canteen and week.docstatus != 2 and str(week.week_start) == source["dates"][0],
              "请核对食堂、周次和食谱状态。")
    preview = flow_assistant.preview(canteen, "menu", str(week.week_start))
    c.require(preview["facts"].get("可见周食谱") == 1 and any(
        a.get("doctype") == c.WEEK and a.get("name") == name for a in preview["sources"]
    ), "未找到唯一匹配的周食谱，请回到编排页核对。")
    return dict(preview, canteen=canteen, week=name)


@frappe.whitelist(methods=["GET"])
def calculate_profiles(week_start=None, week_name=None, plan_batch=None):
    from tongjianyun.recipe_nutrition import for_week

    return for_week(_authorized_source(week_start, week_name, plan_batch))
