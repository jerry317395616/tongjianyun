"""Site layout for Education's native Desk sidebar."""

import frappe
from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization
from frappe.desk.doctype.sidebar.sidebar import LINKED_IDENTITY_FIELDS, get_sidebar_bases, item_key


MODULE = "Education"
GROUPS = (
    ("招生与学籍", "users", "DocType", (
        ("Student Applicant", "招生申请"),
        ("Student Admission", "招生计划"),
        ("Admission Register", "招生登记"),
        ("Student", "学生档案"),
        ("Student Batch Name", "班级管理"),
        ("Course Enrollment", "课程报名"),
        ("Guardian", "监护人"),
        ("Student Log", "学生日志"),
        ("Student Report Generation Tool", "学生报告生成工具"),
    )),
    ("课程与教学", "book-open", "DocType", (
        ("Course", "课程"),
        ("Subject", "科目"),
        ("Program", "培养项目"),
        ("Academic Plan", "教学计划"),
        ("Subject Schedule", "科目排课"),
        ("Subject Scheduling Tool", "批量排课工具"),
        ("Subject Registration", "学生选科"),
        ("Faculty", "教师"),
    )),
    ("考勤与请假", "calendar-check", "DocType", (
        ("Student Attendance Tool", "批量录入考勤"),
        ("Student Attendance", "学生考勤记录"),
        ("Student Leave Application", "学生请假"),
    )),
    ("考核与成绩", "clipboard-check", "DocType", (
        ("Assessment Plan", "考核计划"),
        ("Assessment Group", "考核组"),
        ("Assessment Type", "考核类型"),
        ("Assessment Result", "考核结果"),
        ("Assessment Result Tool", "批量录入考核结果"),
        ("Grade Book", "成绩册"),
        ("Grade Template", "评分模板"),
        ("Grading Scale", "评分等级"),
        ("Assignment Type", "考核项目类型"),
    )),
    ("收费与财务", "wallet", "DocType", (
        ("Fee Term", "收费方案"),
        ("Fee Category", "收费类别"),
        ("Fee Structure", "收费标准"),
        ("Fee Schedule", "收费安排"),
        ("Fee Plan", "收费计划"),
        ("Fees", "收费单"),
        ("Payment Record", "缴费记录"),
    )),
    ("统计报表", "chart-bar", "Report", (
        ("Student Monthly Attendance Sheet", "学生月度考勤表"),
        ("Absent Student Report", "学生缺勤报表"),
        ("Student Batch-Wise Attendance", "按班级统计考勤"),
        ("Student and Guardian Contact Details", "学生及监护人联系方式"),
        ("Student Fee Collection", "学生收费汇总"),
        ("Program wise Fee Collection", "按培养项目统计收费"),
        ("Assessment Plan Status", "考核计划进度"),
        ("Course wise Assessment Report", "按课程统计考核"),
        ("Assessment Statistics", "考核统计"),
        ("Final Assessment Grades", "最终考核成绩"),
        ("Grade Book Statistics", "成绩册统计"),
        ("Hostel Occupancy", "宿舍入住统计"),
    )),
    ("教学资源与测验", "library", "DocType", (
        ("Topic", "课程主题"),
        ("Article", "教学文章"),
        ("Course Activity", "课程学习记录"),
        ("Question", "题库"),
        ("Quiz", "测验"),
        ("Quiz Activity", "测验记录"),
    )),
    ("场地与住宿", "building", "DocType", (
        ("Campus", "校区"),
        ("Building", "楼栋"),
        ("Floor", "楼层"),
        ("Room", "教室"),
        ("Facility", "设施"),
        ("Room Booking", "教室预约"),
        ("Hostel", "宿舍楼"),
        ("Hostel Room", "宿舍房间"),
        ("Hostel Bed", "宿舍床位"),
        ("Hostel Allocation", "住宿分配"),
    )),
    ("典礼与活动", "calendar-days", "DocType", (
        ("Ceremony", "典礼"),
        ("Ceremony Registration", "典礼报名"),
        ("Ceremony Document", "典礼资料"),
        ("Ceremony Document Type", "典礼资料类型"),
    )),
    ("基础设置", "settings", "DocType", (
        ("Academic Year", "学年"),
        ("Academic Term", "学期"),
        ("Intake Year", "入学年份"),
        ("Education Settings", "教育设置"),
        ("Student Category", "学生类别"),
        ("Student Language", "学生语言"),
        ("School House", "学生院舍"),
        ("Program Level", "培养层级"),
        ("Area of Study", "学习领域"),
        ("Area of Specialization", "专业方向"),
        ("Skill Type", "技能类型"),
        ("Skill Level", "技能等级"),
    )),
)


def _catalog():
    entries = {}
    for kind in ("Workspace", "DocType", "Report", "Dashboard", "Page"):
        filters = {"module": MODULE}
        if kind == "Workspace":
            filters["public"] = 1
        elif kind == "DocType":
            filters["istable"] = 0
        fields = ["name", "title"] if kind == "Page" else ["name"]
        for row in frappe.get_all(kind, filters=filters, fields=fields, order_by="name asc"):
            entries[kind, row.name] = row.get("title") or row.name
    return entries


def _link(kind, target, label, *, child=1, icon=None):
    entry = {"type": "Link", "link_type": kind, "link_to": target, "label": label, "child": child}
    if icon:
        entry["icon"] = icon
    return entry


def _section(label, icon, *, closed=1):
    return {"type": "Section Break", "label": label, "icon": icon, "indent": 1,
            "collapsible": 1, "keep_closed": closed}


def _layout(catalog):
    remaining = dict(catalog)
    if remaining.pop(("Workspace", MODULE), None):
        yield _link("Workspace", MODULE, "主页", child=0, icon="house")
    for index, (title, icon, kind, links) in enumerate(GROUPS):
        children = []
        for target, label in links:
            if remaining.pop((kind, target), None):
                children.append(_link(kind, target, label))
        if children:
            yield _section(title, icon, closed=int(index != 0))
            yield from children
    if remaining:
        yield _section("其他教育功能", "more-horizontal")
        for (kind, target), label in remaining.items():
            yield _link(kind, target, label)


def install():
    if "education" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", "Custom Sidebar"):
        return False
    base = get_sidebar_bases([MODULE]).get(MODULE)
    if not base:
        return False

    current = get_customization(MODULE, None)
    sidebar = (frappe.get_doc("Custom Sidebar", current.name, for_update=True) if current else
               frappe.new_doc("Custom Sidebar").update({"module": MODULE, "user": ""}))
    previous = list(sidebar.sidebar_items)
    existing = {item_key(row): row for row in previous}
    base_keys = {item_key(row) for row in base.rows}
    entries = list(_layout(_catalog()))
    if not base.get("name") or base.get("computed"):
        # The explicit groups account for the computed sections and the capped DocType list.
        for row in base.rows:
            if row.type == "Section Break" or row.link_to == "DocType":
                reference = {field: row.get(field) for field in LINKED_IDENTITY_FIELDS}
                reference.update(link_type=row.get("link_type") or "DocType", label=row.label, hidden=1, added=0)
                if row.type == "Section Break":
                    reference["key"] = item_key(row)
                entries.append(reference)

    ordered = []
    changed = False
    for entry in entries:
        key = item_key(entry)
        row = existing.pop(key, None)
        if "added" not in entry:
            entry["added"] = int(key not in base_keys or bool(row and row.added))
        if row is None:
            row = sidebar.append("sidebar_items", entry)
            changed = True
        elif any(row.get(field) != value for field, value in entry.items()):
            row.update(entry)
            changed = True
        ordered.append(row)
    ordered.extend(existing.values())
    if changed or ordered != previous:
        sidebar.set("sidebar_items", ordered)
        for index, row in enumerate(sidebar.sidebar_items, 1):
            row.idx = index
        sidebar.save()
        return True
    return False
