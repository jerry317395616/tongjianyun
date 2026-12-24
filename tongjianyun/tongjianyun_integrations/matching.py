"""One-to-one references in the integration module, never HR or User updates."""

from collections import defaultdict
import re
import secrets

import frappe

from tongjianyun.canteen_ops.common import require


def _mobile(value):
    digits = re.sub(r"[ ()-]", "", str(value or "")).removeprefix("+86")
    return digits if re.fullmatch(r"1[3-9]\d{9}", digits) else ""


def _index(items, key):
    result = defaultdict(list)
    for ref, row in items.items():
        value = (row.get(key) or "").strip()
        if value:
            result[value].append(ref)
    return result


def roster(company):
    fields = ["name", "employee_name", "department", "modified", "cell_number"]
    if frappe.get_meta("Employee").get_field("dingtalk_userid"):
        fields.append("dingtalk_userid")
    employees = frappe.get_all(
        "Employee",
        filters={"company": company, "status": "Active"},
        fields=fields,
        order_by="employee_name, name",
        limit_page_length=0,
    )
    return {
        e.name: dict(
            name=e.employee_name,
            department=e.department,
            version=str(e.modified),
            mobile=_mobile(e.cell_number),
            did=str(e.get("dingtalk_userid") or "").strip(),
        )
        for e in employees
    }


def snapshot(departments, people, local):
    """Use phone numbers only in memory. Keep a suggestion and the roster version it relied on."""
    phones = _index(local, "mobile")
    records = {}
    for uid, row in people.items():
        matches = phones.get(_mobile(row["mobile"]), [])
        hint = matches[0] if len(matches) == 1 else ""
        records[uid] = dict(
            key=secrets.token_hex(12),
            name=row["name"],
            title=row["title"],
            departments=row["departments"],
            hint=hint,
            version=local[hint]["version"] if hint else "",
            shared=len(matches) > 1,
        )
    return dict(departments=departments, people=records)


def _suggest(uid, row, local, ids, names, taken):
    ids_for_user = ids.get(uid, [])
    phone = row.get("hint")
    if phone and (phone not in local or local[phone]["version"] != row.get("version")):
        phone = None
    by_id = ids_for_user[0] if len(ids_for_user) == 1 else None
    if len(ids_for_user) > 1 or (by_id and phone and by_id != phone):
        return "", "档案信息冲突"
    employee = by_id or phone
    if employee:
        reason = "已有钉钉 ID" if by_id else "手机号一致"
    else:
        if row.get("shared"):
            return "", "手机号重复"
        same = names.get(row["name"], [])
        if len(same) != 1:
            return "", "同名待核对" if same else "未找到匹配"
        employee, reason = same[0], "仅姓名一致"
    if employee in taken:
        return "", "档案已关联"
    if local[employee]["did"] not in ("", uid):
        return "", "原考勤 ID 不同"
    return employee, reason


def display(snap, bindings, local):
    """No provider ID or phone number is sent to the browser."""
    ids = _index(local, "did")
    names = _index(local, "name")
    taken = {link["employee"] for link in bindings.values()}
    people = []
    active = snap.get("people", {})
    for uid, row in active.items():
        link = bindings.get(uid)
        public = {field: row[field] for field in ("name", "title", "departments", "key")}
        if link:
            employee = link["employee"]
            current = local.get(employee)
            valid = bool(
                current
                and current["did"] in ("", uid)
                and link["name"] == row["name"]
                and (not ids.get(uid) or ids[uid] == [employee])
            )
            public.update(bound=employee, reason="已确认" if valid else "关联需复核", review=not valid)
        else:
            suggestion, reason = _suggest(uid, row, local, ids, names, taken)
            public.update(suggestion=suggestion, reason=reason)
        people.append(public)
    for uid, link in bindings.items():
        if uid not in active:
            people.append(
                dict(
                    key=link["key"],
                    name=link["name"],
                    title="",
                    departments=[],
                    absent=True,
                    bound=link["employee"],
                    reason="本次未返回",
                    review=True,
                )
            )
    employees = [
        dict(id=ref, name=e["name"], department=e["department"], version=e["version"], taken=ref in taken)
        for ref, e in local.items()
    ]
    return people, employees


def change(snap, bindings, local, key, employee, employee_version):
    people = snap.get("people", {})
    if not employee:
        uid = next((uid for uid, link in bindings.items() if people.get(uid, link)["key"] == key), None)
        require(uid, "关联已变化，请刷新后重试。")
        del bindings[uid]
        return "解除关联"
    uid = next((uid for uid, row in people.items() if row["key"] == key), None)
    require(uid and uid not in bindings, "人员已关联或通讯录已更新，请刷新。")
    require(
        isinstance(employee, str) and employee in local and local[employee]["version"] == employee_version,
        "本园员工档案已变更，请刷新后重新选择。",
    )
    require(not any(link["employee"] == employee for link in bindings.values()), "该员工已关联其他人员。")
    require(
        local[employee]["did"] in ("", uid)
        and not any(e["did"] == uid and ref != employee for ref, e in local.items()),
        "与现有考勤 ID 冲突，请先核对原档案。",
    )
    bindings[uid] = dict(key=key, name=people[uid]["name"], employee=employee)
    return "确认关联"
