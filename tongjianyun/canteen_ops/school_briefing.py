"""Join visible class rosters to submitted attendance and meal feedback locally."""
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_population as population
from tongjianyun.canteen_ops import common, home_tasks, meal_operations as ops, term_schedule
from tongjianyun.meal_kitchen import SLOTS


def _roster(board):
    filters = {"company": board.site.company, "disabled": 0}
    if getattr(board.site, "class_only", False):
        from tongjianyun.canteen_ops import class_desk

        groups = {name: name for name in class_desk.classes(board.site, board.day)}
    else:
        rows = home_tasks.visible("Student Batch Name", filters, ("name", "batch_name", "start_date", "end_date"))
        groups = {r.name: r.batch_name or r.name for r in rows
                  if (not r.start_date or getdate(r.start_date) <= board.day)
                  and (not r.end_date or getdate(r.end_date) >= board.day)}
        board.listing("Student Batch Name", "核对本园班级有效期", filters)
    board.facts["适用班级"] = len(groups)
    if not groups:
        board.lines.append("未见覆盖所选日期的启用班级，请核对班级有效期与可见范围。")
        return groups, {}

    field = population.STUDENT_BATCH_FIELD
    filters = {field: ["in", list(groups)], "enabled": 1}
    fields = ("name", field, "enabled", "alumni", "docstatus", "joining_date", "date_of_leaving")
    students = home_tasks.visible("Student", filters, fields)
    board.listing("Student", "检查归班与入离园日期", filters)
    # Reuse only the per-row enrollment rule. The planning snapshot reads the whole school.
    roster = {}
    invalid = 0
    for row in students:
        if row.joining_date and row.date_of_leaving and getdate(row.joining_date) > getdate(row.date_of_leaving):
            invalid += 1
        elif row.get(field) in groups and population._active(row, board.day):
            roster[row.name] = row.get(field)
    board.facts.update({"当前启用档案": len(students), "当日可见在册学生": len(roster),
                        "未见在册学生班级": len(groups) - len(set(roster.values()))})
    if invalid:
        board.facts["入离园日期倒置未计入"] = invalid
    return groups, roster


def _meal_only_exemptions(board, groups, roster, statuses):
    """Never excuse academic schedules, started roll calls, or a different school's classes."""
    from tongjianyun.education_meal_classes import MEAL_ONLY

    exempt = set(frappe.get_all("Student Batch Name", filters={
        "company": board.site.company, "name": ["in", list(groups)],
        MEAL_ONLY: 1, "course": ["is", "not set"],
    }, pluck="name"))
    exempt.difference_update(roster[student] for student in statuses)
    if exempt:
        batches = ["in", sorted(exempt)]
        exempt.difference_update(frappe.get_all("Subject Schedule", filters={
            "student_batch": batches, "schedule_date": board.day, "docstatus": 1,
        }, pluck="student_batch"))
        drafts = home_tasks.visible("Student Attendance", {
            "date": board.day, "docstatus": 0, "student_batch": batches, "student": ["in", list(roster)],
        }, ("student_batch",))
        exempt.difference_update(row.student_batch for row in drafts)
    return exempt


def _attendance(board, groups, roster, off_day):
    if not frappe.has_permission("Student Attendance", "read"):
        board.lines.append("当前账号无学生考勤读取权限，请由有权限的教师核对点名记录。")
        return {}
    filters = {"date": board.day, "docstatus": 1, "student_batch": ["in", list(groups)]}
    board.listing("Student Attendance", "核对当日已提交点名", filters)
    if not roster:
        return {}
    statuses = defaultdict(set)
    for row in home_tasks.visible("Student Attendance", {**filters, "student": ["in", list(roster)]},
                                  ("student", "student_batch", "status")):
        if row.student in roster and roster[row.student] == row.student_batch:
            statuses[row.student].add(row.status)
    exempt = _meal_only_exemptions(board, groups, roster, statuses) if off_day else set()
    if exempt:
        board.facts["无供餐免点名班级"] = len(exempt)
    counts = defaultdict(Counter)
    for student, group in roster.items():
        if group in exempt:
            continue
        seen = statuses.get(student, set())
        status = next(iter(seen)) if len(seen) == 1 else None
        counts[group][status if status in ("Present", "Absent", "Leave", "On Leave") else "unknown"] += 1
    total = sum(counts.values(), Counter())
    board.facts["当日有考勤记录人数"] = len(statuses)
    if counts:
        board.facts["学生考勤缺失或待核对"] = total["unknown"]
    if sum(total.values()) > total["unknown"]:
        board.facts.update({"点名出勤": total["Present"], "点名缺勤": total["Absent"],
                            "点名请假": total["Leave"] + total["On Leave"]})
    return counts


def _meals(board, groups, enrolled, attendance, off_day):
    if not frappe.has_permission(ops.FEEDBACK, "read"):
        board.lines.append("当前账号无班级进餐反馈读取权限，未统计就餐人次。")
        return None
    filters = dict(board.scope, service_date=board.day, student_group=["in", list(groups)], docstatus=["<", 2])
    fields = ("name", "student_group", "meal_type", "attendance", "docstatus")
    rows = home_tasks.visible(ops.FEEDBACK, filters, fields)
    board.listing(ops.FEEDBACK, "核对当日班级进餐反馈与草稿", filters)
    submitted = [r for r in rows if r.docstatus == 1]
    board.facts.update({"已提交班级反馈": len(submitted), "班级反馈草稿": sum(r.docstatus == 0 for r in rows)})
    if not off_day:
        board.facts["未见已提交反馈的班级"] = len(groups) - len({r.student_group for r in submitted})
    meals = defaultdict(dict)
    above = different = compared = total = 0
    for row in submitted:
        group, n = row.student_group, row.attendance
        if row.meal_type not in SLOTS or n is None or n < 0:
            board.lines.append("有反馈单缺少有效餐次或人数，未计入就餐人次。")
            board.link(ops.FEEDBACK, row, "核对反馈人数")
            continue
        total += n
        detail = f"{row.meal_type} {n} 人"
        att = attendance.get(group)
        comparable = att and not att["unknown"]
        if comparable:
            compared += 1
            if n != att["Present"]:
                different += 1
                detail += f"（较出勤 {n - att['Present']:+d}）"
        if n > enrolled[group]:
            above += 1
            detail += "，超过可见在册"
        if n > enrolled[group] or (comparable and n != att["Present"]):
            board.link(ops.FEEDBACK, row, f"{groups[group]} · {row.meal_type} · 核对人数")
        meals[group][row.meal_type] = detail
    if meals:
        board.facts["反馈就餐人次"] = total
        board.facts["超过可见在册的班餐次"] = above
    if compared:
        board.facts.update({"考勤可比班餐次": compared, "就餐与出勤人数不同的班餐次": different})
    for row in rows:
        if row.docstatus == 0:
            board.link(ops.FEEDBACK, row, f"{groups[row.student_group]} · {row.meal_type} · 复核草稿")
    return meals


def _staff(board):
    if frappe.has_permission("Employee", "read"):
        filters = {"company": board.site.company, "status": "Active"}
        staff = home_tasks.visible("Employee", filters, ("name", "designation"))
        board.listing("Employee", "核对本园在职教职工与岗位", filters)
        board.facts["当前在职教职工"] = len(staff)
        if staff:
            board.facts["在职未填岗位"] = sum(not r.designation for r in staff)
        check_attendance = bool(staff) and board.day <= getdate()
        if (check_attendance and frappe.db.exists("DocType", "Attendance")
                and frappe.has_permission("Attendance", "read")):
            filters = {"company": board.site.company, "attendance_date": board.day, "docstatus": 1}
            board.listing("Attendance", "核对本园已提交教职工考勤", filters)
            rows = home_tasks.visible("Attendance", {**filters, "employee": ["in", [r.name for r in staff]]},
                                      ("employee", "status"))
            board.facts["当前在职中当日有考勤人数"] = len({r.employee for r in rows})
            if rows:
                board.facts["教职工出勤记录"] = sum(r.status == "Present" for r in rows)
                board.facts["教职工其他考勤记录"] = sum(r.status != "Present" for r in rows)
        elif check_attendance:
            board.lines.append("未取得教职工考勤读取权限或未启用考勤，不能据在职人数判断到岗。")
    else:
        board.lines.append("当前账号无教职工档案读取权限，未统计在职与到岗情况。")
    if frappe.has_permission(common.CREDENTIAL, "read"):
        filters = dict(board.scope, subject_kind="从业人员", docstatus=1,
                       to_date=["between", [board.day, board.day + timedelta(days=30)]])
        board.facts["本食堂从业人员30天内到期证照"] = len(home_tasks.visible(common.CREDENTIAL, filters))
        board.listing(common.CREDENTIAL, "核对从业人员证照到期与续办", filters)


def day_records(board, groups, roster):
    off_day = term_schedule.off_service_day(board.site, board.day)
    if off_day:
        board.facts["学期日历无供餐"] = 1
        board.lines.append("学期供餐日历当日不供餐，不催办进餐反馈。已有记录和课程班考勤仍需核对。")
    attendance = _attendance(board, groups, roster, off_day)
    meals = _meals(board, groups, Counter(roster.values()), attendance, off_day)
    return attendance, meals, off_day


def populate(board):
    groups, roster = _roster(board)
    if groups and board.day <= getdate():
        enrolled = Counter(roster.values())
        attendance, meals, off_day = day_records(board, groups, roster)
        for group, label in groups.items():
            parts = [label, f"可见在册 {enrolled[group]} 人"]
            if group in attendance:
                att = attendance[group]
                if att["unknown"] == enrolled[group]:
                    parts.append("考勤待核")
                else:
                    parts.append(f"已登记出勤 {att['Present']} 人，待核 {att['unknown']} 人")
            if meals and group in meals:
                parts.extend(meals[group][slot] for slot in SLOTS if slot in meals[group])
            elif meals is not None and not off_day:
                parts.append("未见可统计的已提交反馈")
            board.lines.append(" · ".join(parts))
    elif groups:
        board.lines.append("所选日期尚未到，暂不核对实际出勤与进餐反馈。")
        enrolled = Counter(roster.values())
        board.lines.extend(f"{label} · 预计在册 {enrolled[group]} 人" for group, label in groups.items())
    # A class teacher may have Employee read access to their own HR profile.
    # That does not make a class summary a school-wide staff report.
    if not getattr(board.site, "class_only", False):
        _staff(board)
    board.note = ("仅统计本园当前可见归班档案，按所选日核对入离园日期，不能还原历史名册。"
                  "就餐人次只计本食堂已提交的班级反馈，按餐累计。未见记录不能推定缺勤或未就餐，人数差异请逐餐核实。")
