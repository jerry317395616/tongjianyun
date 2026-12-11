"""Planning references for preschool menus, based on enrolled children on each service date."""

from collections import Counter

import frappe
from frappe.utils import getdate

from tongjianyun.meal_population import STUDENT_BATCH_FIELD, _active
from tongjianyun.nutrition_math import NUTRIENTS

VERSION = "preschool-dris2023-v1"
SOURCE = "托儿所幼儿园卫生保健工作规范（卫妇社发〔2012〕35号） · 中国居民膳食营养素参考摄入量（2023版）表3、表4"
MODES = {"全日制": 0.8, "寄宿制": 0.9}
SOURCES = [
    ("托幼卫生保健工作规范 · 儿童膳食", "https://www.nhc.gov.cn/wjw/c100175/201205/e3000d6d39f44e8c8446916e5249308c.shtml"),
    ("DRIs 2023 · 表3", "https://www.cnsoc.org/www/@80df2091-d3e8-4ec6-bda2-8cb154e577d0.jpg"),
    ("DRIs 2023 · 表4", "https://www.cnsoc.org/www/@3ebae6a4-55a0-4456-b34c-b22db1bd7c0f.jpg"),
]
# EER at moderate activity (kcal/day), RNI for other nutrients. Pairs are boys, girls.
ENERGY = {3: (1250, 1150), 4: (1300, 1250), 5: (1400, 1300), 6: (1600, 1450)}
KEYS = ("energy", "protein", "calcium", "iron", "zinc", "vitamin_a", "vitamin_b1", "vitamin_b2", "vitamin_c")
SEX = {"Male": "boys", "男": "boys", "Female": "girls", "女": "girls"}
SNAPSHOT = "preschool_nutrition_reference"


def standard(mode):
    if mode not in MODES:
        raise ValueError("请选择全日制或寄宿制。")
    return {"source": SOURCE, "template": VERSION, "mode": mode, "rows": []}


def roster_by_day(company, dates):
    batches = frappe.get_all("Student Batch Name", filters={"company": company, "disabled": 0},
                             fields=["name", "start_date", "end_date"])
    by_name = {row.name: row for row in batches}
    students = frappe.get_all("Student", filters={STUDENT_BATCH_FIELD: ["in", list(by_name)], "enabled": 1},
                              fields=[STUDENT_BATCH_FIELD, "date_of_birth", "gender", "enabled", "alumni",
                                      "docstatus", "joining_date", "date_of_leaving"]) if batches else []
    result = {}
    for date in dates:
        day = getdate(date)
        enrolled = []
        for student in students:
            batch = by_name[student[STUDENT_BATCH_FIELD]]
            if (batch.start_date and day < batch.start_date) or (batch.end_date and day > batch.end_date):
                continue
            if _active(student, day):
                enrolled.append(student)
        result[date] = summarize_roster(day, enrolled)
    return result


def summarize_roster(day, students):
    counts = Counter()
    missing_birth = missing_sex = outside = 0
    for student in students:
        birth = student.get("date_of_birth")
        sex = SEX.get(student.get("gender"))
        age = None
        if birth and getdate(birth) <= day:
            birth = getdate(birth)
            age = day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))
        if age is None:
            missing_birth += 1
        elif age not in ENERGY:
            outside += 1
        if not sex:
            missing_sex += 1
        if age in ENERGY and sex:
            counts[age, sex] += 1
    groups = [dict(age=age, boys=counts[age, "boys"], girls=counts[age, "girls"]) for age in ENERGY]
    return dict(groups=groups, total=len(students), missing_birth=missing_birth, missing_sex=missing_sex,
                outside=outside, ready=bool(students) and sum(counts.values()) == len(students))


def targets(roster, mode):
    if not roster["ready"]:
        return {}
    sums = Counter()
    for group in roster["groups"]:
        age = group["age"]
        young = age == 3
        for index, count in enumerate((group["boys"], group["girls"])):
            refs = (ENERGY[age][index], 35 if age == 6 else 30, 500 if young else 600, 10,
                    4 if young else 5.5, ((340, 330) if young else (390, 380))[index],
                    0.6 if young else 0.9, ((0.7, 0.6) if young else (0.9, 0.8))[index], 40 if young else 50)
            for key, value in zip(KEYS, refs, strict=True):
                sums[key] += count * value
    return {key: amount / roster["total"] * (MODES[mode] if key in ("energy", "protein") else 0.8)
            for key, amount in sums.items()}


def comparison(key, value, target, missing):
    label, unit = NUTRIENTS[key]
    delta = value - target if value is not None and target is not None else None
    status = missing or ("低于参考目标" if round(delta, 8) < 0 else "达标")
    return dict(key=key, label=label, unit=unit, value=value, min=target, delta=delta, status=status)


def rates(rows):
    checked = [row for row in rows if row["delta"] is not None]
    rate = (round(100 * sum(row["status"] == "达标" for row in checked) / len(rows))
            if rows and len(rows) == len(checked) else None)
    return dict(expected=len(rows), checked=len(checked), rate=rate)


def evaluate(totals, expected, roster, mode):
    daily = {item["date"]: {m["key"]: m for m in item["metrics"]} for item in totals["days"]}
    meals = {(m["date"], m["meal"]) for m in totals["meals"]}
    comparisons, days = [], {}
    for date, slots in expected.items():
        if not slots:
            continue
        refs = targets(roster[date], mode)
        pending = any((date, slot) not in meals for slot in slots)
        rows = []
        for key in KEYS:
            metric = daily.get(date, {}).get(key, {})
            value = metric.get("value") if metric.get("total") and metric["covered"] == metric["total"] and not pending else None
            missing = "待编排" if pending else "资料待补" if value is None else "学籍待补" if not refs else ""
            rows.append(dict(date=date, scope="每日", estimated=bool(metric.get("estimated")),
                             **comparison(key, value, refs.get(key), missing)))
        comparisons.extend(rows)
        days[date] = rates(rows)
    averages = []
    for key in KEYS if days else ():
        rows = [r for r in comparisons if r["key"] == key]
        count = sum(roster[r["date"]]["total"] for r in rows)

        def weighted(field):
            if count and all(roster[r["date"]]["total"] and r[field] is not None for r in rows):
                return sum(r[field] * roster[r["date"]]["total"] for r in rows) / count
            return None

        missing = next((r["status"] for r in rows if r["delta"] is None), "")
        averages.append(dict(estimated=any(row["estimated"] for row in rows),
                             **comparison(key, weighted("value"), weighted("min"), missing)))
    return dict(week=rates(averages), days=days, comparisons=comparisons, averages=averages)
