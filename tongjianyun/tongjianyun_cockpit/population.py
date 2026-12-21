"""Aggregate reference targets, never disclose student identities to the dashboard."""

from collections import Counter

import frappe
from frappe.utils import getdate
from tongjianyun import (
    preschool_nutrition as preschool,
    student_presence,
    weekly_menu_checks,
)
from tongjianyun.tongjianyun_supervision import geography
from .business import references


def targets(day, students, stage, mode):
    preschool_site = stage == "幼儿园" or (not stage and bool(mode))
    if preschool_site:
        summary = preschool.summarize_roster(day, students)
        groups = {
            str(g["age"]) + " 岁": g["boys"] + g["girls"] for g in summary["groups"]
        }
        values = preschool.targets(summary, mode) if mode in preschool.MODES else {}
        label = "托幼分龄 · " + (
            mode if mode in preschool.MODES else "请配置托幼营养模板"
        )
        missing = len(students) - sum(groups.values())
    elif (
        stage
        in ("小学", "初中", "高中", "九年一贯制", "十二年一贯制", "完全中学", "中职")
        and not mode
    ):
        table = references()
        totals, groups = Counter(), Counter()
        for r in students:
            birth = r.get("date_of_birth")
            sex = preschool.SEX.get(r.get("gender"))
            if not birth or not sex:
                continue
            birth = getdate(birth)
            age = (
                day.year
                - birth.year
                - ((day.month, day.day) < (birth.month, birth.day))
            )
            if not 6 <= age <= 17:
                continue
            low = age // 3 * 3
            band = f"{low}–{low + 2} 岁"
            groups[band] += 1
            totals.update(table[band + " · " + ("男" if sex == "boys" else "女")])
        missing = len(students) - sum(groups.values())
        values = (
            {k: round(v / len(students), 2) for k, v in totals.items()}
            if not missing
            else {}
        )
        label = "WS/T 554—2017 · 全天参考"
    else:
        return dict(
            label="请核对学校学段与营养模板", total=len(students), groups={}, values={}
        )
    return dict(
        label=label,
        groups={k: n for k, n in sorted(groups.items()) if n},
        total=len(students),
        missing=missing,
        values={k: round(v, 2) for k, v in values.items()},
    )


def reference(ctx, day):
    if not ctx.aggregate_students or not (
        ctx.local or "manage" in ctx.rights or {"students", "leaves"} <= ctx.rights
    ):
        return None
    if not frappe.db.exists("DocType", student_presence.BATCH):
        return None
    stage = frappe.db.get_value(
        geography.PROFILE, dict(company=ctx.co, disabled=0), "stage"
    )
    try:
        config = weekly_menu_checks._standard(ctx.id)
    except (ValueError, frappe.ValidationError):
        config = {}
    mode = (
        (config or {}).get("mode")
        if (config or {}).get("template") == preschool.VERSION
        else None
    )
    _, roster = student_presence.roster([ctx.co], day)
    off = student_presence.excluded(roster, day)
    active = list(roster.keys() - off)
    people = (
        student_presence.rows(
            "Student", dict(name=["in", active]), "date_of_birth gender"
        )
        if active
        else []
    )
    return dict(
        **targets(day, people, stage, mode),
        day=str(day),
        excluded=len(off),
        preschool=stage == "幼儿园" or bool(mode),
    )
