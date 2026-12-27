"""Denominators are always explicit. Agreement with a teacher is not a ground-truth label."""

from collections import defaultdict
from datetime import datetime
from . import rules as r


def ratio(part, total):
    return round(100 * part / total, 1) if total else None


def valid_count(values):
    return sum(values) if values and all(x is not None for x in values) else None


def final_count(row):
    return (
        row["final"]
        if row["verified"]
        else row["reported"]
        if row["base"] == r.MATCH and not row["issue"] and not row["action"]
        else None
    )


def meal_groups(rows, dimension, totals=None):
    buckets = defaultdict(list)
    for row in rows:
        if dimension == "slots":
            key = (row["day"], row["meal"])
        elif dimension == "classes":
            key = (row["day"], row["batch"])
        else:
            key = (row["batch"],)
        buckets[key].append(row)
    out = []
    for key, bucket in buckets.items():
        first = bucket[0]
        count = len(bucket)
        slot = dimension == "slots"
        whole = dimension == "meal-stats"
        done = [row for row in bucket if row["difference"] is not None]
        same = sum(row["difference"] == 0 for row in done)
        reviewed = sum(row["verified"] for row in bucket)
        full = (totals or {}).get(key, {}) if slot else {}
        out.append(
            dict(
                label=first["meal"] if slot else first["label"],
                batch="" if slot else first["batch"],
                day=None if whole else first["day"],
                meal=first["meal"] if slot else "",
                total=count,
                kind=dimension,
                reports=sum(row["reported"] is not None for row in bucket),
                reported=valid_count([row["reported"] for row in bucket]),
                observed=sum(row["detected"] is not None for row in bucket),
                detected=valid_count([row["detected"] for row in bucket]),
                accepted=valid_count([final_count(row) for row in bucket]),
                matched=same,
                compared=len(done),
                verified=reviewed,
                different=len(done) - same,
                rate=ratio(same, len(done)),
                issues=sum(row["issue"] for row in bucket),
                plan=full.get("plan"),
                actual=full.get("actual"),
            )
        )
    return out


def staff_groups(rows, dimension):
    buckets = defaultdict(list)
    for row in rows:
        key = row["employee"] if dimension == "month" else row["day"]
        buckets[key].append(row)
    out = []
    for key, bucket in buckets.items():
        first = bucket[0]
        month = dimension == "month"
        scheduled = [row for row in bucket if row["window"]]
        checked = [row["final"] for row in bucket if row["verified"]]
        out.append(
            dict(
                label=first["label"] if month else str(key),
                employee=key if month else "",
                day=None if month else key,
                kind=dimension,
                total=len(bucket),
                scheduled=len(scheduled),
                marks=sum(row["marks"] for row in bucket),
                seen=sum(bool(row.get("arrival")) for row in bucket),
                complete=sum(bool(row["arrival"] and row["departure"]) for row in bucket),
                verified=len(checked),
                issues=sum(row["issue"] for row in bucket),
                normal=sum(result["result"] == "正常" for result in checked),
                leave=sum(result["result"] == "请假" for result in checked),
                attention=sum(
                    result["result"] in ("迟到", "早退", "迟到且早退", "未在岗") for result in checked
                ),
            )
        )
    return out


def accuracy(staff, passes, meals, can_staff, can_meals):
    groups = []
    if can_staff:
        # A sign-in or QR confirmation cannot measure visual recognition accuracy.
        passes = [row for row in passes if not row.get("manual")]
        staff = [row for row in staff if not row.get("manual")]
        identified = [row for row in passes if row["base"] == "候选通行" and row["verified"]]
        groups.append(
            (
                "通行候选一致率",
                len(passes),
                [
                    row["action"] == "确认通行" and row["original"] == row["final"]["employee"]
                    for row in identified
                ],
                "有候选且人工确认或排除的通行，排除计不一致",
            )
        )
        matched = []
        for row in staff:
            if not row["verified"] or not row["arrival"] or not row["departure"]:
                continue
            value = row["final"]
            matched.append(
                all(
                    value.get(k)
                    and row[k].replace(second=0, microsecond=0) == datetime.fromisoformat(str(value[k]))
                    for k in ("arrival", "departure")
                )
            )
        groups.append(("到离时间一致率", len(staff), matched, "双向影像齐全且人工核实，以分钟比较"))
    if can_meals:
        truth = [
            row["detected"] == row["final"]
            for row in meals
            if row["verified"] and row["detected"] is not None
        ]
        groups.append(("就餐人数核实一致率", len(meals), truth, "视觉人数与独立人工核实人数完全相同"))
        groups.append(
            (
                "教师反馈一致率",
                len(meals),
                [row["difference"] == 0 for row in meals if row["difference"] is not None],
                "只比较视觉与教师反馈，不能代表模型准确率",
            )
        )
    return [
        dict(
            label=name,
            total=total,
            samples=len(results),
            correct=sum(results),
            rate=ratio(sum(results), len(results)),
            description=note,
        )
        for name, total, results, note in groups
    ]
