"""Same per-child plan and recipe snapshots for the screen, native export and print."""
from html import escape

import frappe

from tongjianyun.analysis_engine import analyze
from tongjianyun.recipe_nutrition import for_week
from tongjianyun.report_sources import load_source


def _value(metric):
    if not metric or metric["value"] is None:
        return "待核对"
    value = f"{metric['value']:,.2f}".rstrip("0").rstrip(".")
    return value + (" *" if metric["estimated"] else "")


def _table(headings, rows):
    columns = "".join(f'<th scope="col">{escape(str(v))}</th>' for v in headings)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="ts-scroll"><table><thead><tr>{columns}</tr></thead><tbody>{body}</tbody></table></div>'


def _rows(source, analysis, nutrition):
    data = []

    def add(section, label, value, unit, note, **details):
        data.append({**source["source"], "section": section, "metric": label, "amount": value,
                     "unit": unit, "detail": note, **details})

    add("食谱结构", "编排天数", analysis["day_count"], "天", "按食谱周表")
    add("食谱结构", "周食材种类", analysis["food_count"], "种", "按物料编码去重")
    for day, count in analysis["daily_foods"].items():
        add("食谱结构", "食材种类", count, "种", "当日计划", day=day)

    for day in nutrition["days"] + [dict(date=None, metrics=nutrition["metrics"])]:
        for m in day["metrics"]:
            note = "待核对" if m["value"] is None else "含估算" if m["estimated"] else "档案计算"
            add("每日营养" if day["date"] else "全周营养", m["label"], m["value"], m["unit"], note,
                day=day["date"])

    for food in analysis["foods"]:
        add("食材带量", food["name"], float(food["daily_quantity"]), food["uom"] + "/人日",
            f"计划毛重，周人均合计 {float(food['quantity']):.6g} {food['uom']}", ingredient_code=food["code"])
    return data


def _render(source, analysis, nutrition):
    by_day = [{item["key"]: item for item in day["metrics"]} for day in nutrition["days"]]
    matrix = [
        (m["label"], m["unit"], *(_value(day.get(m["key"])) for day in by_day), _value(m))
        for m in nutrition["metrics"]
    ]
    dates = source["dates"]
    ingredients = [(f["name"], f["uom"], f'{float(f["quantity"]):.6g}', f'{float(f["daily_quantity"]):.6g}')
                   for f in analysis["foods"]]
    basis = "审核快照" if nutrition.get("frozen") else "食谱配方"
    return (
        '<section class="tjy-inline-analysis"><div class="tjy-inline-sheet">'
        f'<h3>{escape(dates[0])} 至 {escape(dates[-1])} · 每人计划营养</h3>'
        f'<p>依据{basis}与营养档案计算。* 表示含估算值，缺少依据时标记为待核对。全周合计按人统计。</p>'
        + _table(["营养指标", "单位", *(d[5:] for d in dates), "全周合计"], matrix)
        + f'<h3>食材计划毛重 · {analysis["food_count"]} 种</h3>'
        + _table(["食材", "单位", "周人均", "日人均"], ingredients)
        + "</div></section>"
    )


def execute(filters=None):
    if frappe.session.user == "Guest":
        frappe.throw("请先登录。", frappe.AuthenticationError)
    source = load_source(frappe._dict(filters or {}))
    analysis = analyze(source["details"], source["dates"])
    nutrition = for_week(source)
    return columns(), _rows(source, analysis, nutrition), _render(source, analysis, nutrition), None, [], 1


def columns():
    return [{"fieldname": name, "label": label, "fieldtype": kind, "width": width} for name, label, kind, width in (
        ("section", "分析内容", "Data", 110), ("day", "供餐日期", "Date", 115),
        ("metric", "指标／食材", "Data", 170), ("amount", "计划量", "Float", 135),
        ("unit", "单位", "Data", 105), ("detail", "计量依据", "Data", 250),
        ("ingredient_code", "物料编码", "Data", 180))]
