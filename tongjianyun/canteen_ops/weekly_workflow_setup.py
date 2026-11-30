"""Provision the packaged native weekly workflow and its application-owned permissions."""
import json
from pathlib import Path

import frappe


def _definition():
    return json.loads(Path(__file__).with_name("weekly_meal_workflow.json").read_text(encoding="utf-8"))


def ensure_weekly_workflow():
    """Seed a missing workflow after install/migrate and preserve site-managed definitions."""
    frappe.only_for("System Manager")
    bundle = _definition()
    name = bundle["workflow"]["workflow_name"]
    existing_type = frappe.db.get_value("Workflow", name, "document_type")
    if existing_type is None:
        return _install(bundle)
    if existing_type != bundle["target_doctype"]["name"]:
        frappe.throw("同名工作流已用于其他单据类型，请核对「本周供餐」配置。")
    sync_weekly_access()
    return name


def sync_weekly_access():
    """Update the application-owned role grants without toggling a live workflow."""
    frappe.only_for("System Manager")
    target = _definition()["target_doctype"]
    if not frappe.db.exists("DocType", target["name"]):
        return
    schema = frappe.get_doc("DocType", target["name"], for_update=True)
    if not schema.custom or schema.module != "Tongjianyun":
        frappe.throw("请核对本周供餐单据类型的归属。")
    grants = target["permissions"][1:]
    changed = False
    for entry in grants:
        row = next((r for r in schema.permissions if r.role == entry["role"] and not r.permlevel and not r.if_owner), None)
        if row is None:
            schema.append("permissions", entry)
            changed = True
        elif any(row.get(k) != v for k, v in entry.items()):
            row.update(entry)
            changed = True
    if changed:
        schema.save()
    if frappe.db.exists("Custom DocPerm", {"parent": schema.name}):
        # Sites with customized roles read only Custom DocPerm.
        for entry in grants:
            key = dict(parent=schema.name, role=entry["role"], permlevel=0, if_owner=0)
            name = frappe.db.get_value("Custom DocPerm", key, "name")
            if name:
                frappe.db.set_value("Custom DocPerm", name, entry)
            else:
                frappe.get_doc(dict(doctype="Custom DocPerm", parenttype="DocType",
                                    parentfield="permissions", **key) | entry).insert()
    frappe.clear_cache(doctype=schema.name)


def install():
    """Run as Administrator with bench execute, before enabling the workflow."""
    frappe.only_for("System Manager")
    bundle = _definition()
    if frappe.db.exists("Workflow", {"document_type": bundle["target_doctype"]["name"], "is_active": 1}):
        frappe.throw("请在总工作流停用时更新定义。")
    return _install(bundle)


def _install(bundle):
    target, definition = bundle["target_doctype"], bundle["workflow"]
    name, dt = definition["workflow_name"], target["name"]
    workflow = frappe.get_doc("Workflow", name, for_update=True) if frappe.db.exists("Workflow", name) else None
    if workflow:
        states = {r.state for r in workflow.states}
        if workflow.document_type != dt or workflow.is_active:
            frappe.throw("同名工作流的单据类型或启用状态有变化，请核对。")
        if states != {r["state"] for r in definition["states"]}:
            old_edges = {(r.state, r.action, r.next_state) for r in workflow.transitions}
            expected = {("准备中", "开始本周供餐", "执行中"), ("执行中", "送交周核验", "待周核验"),
                        ("待周核验", "退回补办", "执行中"), ("待周核验", "确认本周供餐完成", "本周供餐完成")}
            v1 = old_edges == expected and states == {"准备中", "执行中", "待周核验", "本周供餐完成"}
            # Compare the managed v2 actions, roles and conditions before replacing its terminal milestone.
            target_v2 = [(r["state"], r["action"], r["next_state"], r["allowed"], r.get("condition") or "",
                          int(r["allow_self_approval"])) for r in definition["transitions"][:12]]
            tail = target_v2[-1]
            target_v2[-1] = (tail[0], "确认本周供餐完成", "本周供餐完成", *tail[3:])
            actual = [(r.state, r.action, r.next_state, r.allowed, r.condition or "", int(r.allow_self_approval))
                      for r in workflow.transitions]
            v2 = (set(actual) == set(target_v2) and len(actual) == 12
                  and states == {r[0] for r in target_v2} | {"本周供餐完成"})
            if not (v1 or v2):
                frappe.throw("现场工作流定义不同，请先核对既有配置。")
            if frappe.db.exists(dt, {"workflow_state": "本周供餐完成"}):
                frappe.throw("已有旧版完成的总单，请先保留原核验记录并制定逐单迁移方案。")
            if frappe.db.exists(dt, {"workflow_state": "执行中", "docstatus": ("<", 2)}):
                frappe.throw("存在旧版执行中总单，请先确认这些总单对应的业务阶段。")
    if frappe.db.exists("DocType", dt):
        schema = frappe.get_doc("DocType", dt)
        if not schema.custom or schema.module != target["module"] or not schema.is_submittable:
            frappe.throw("本周供餐单据类型的定义与安装包不匹配。")
        known = {f.fieldname: f for f in schema.fields}
        changed = False
        for field in target["fields"]:
            existing = known.get(field["fieldname"])
            if existing and existing.fieldtype != field["fieldtype"]:
                frappe.throw(f"字段 {existing.fieldname} 的类型与安装包不匹配。")
            if not existing:
                schema.append("fields", field)
                changed = True
            elif field["fieldname"] == "return_reason" and existing.depends_on != field.get("depends_on"):
                existing.depends_on = field["depends_on"]
                changed = True
        if changed:
            schema.save()
    else:
        frappe.get_doc(target).insert()
    sync_weekly_access()
    from tongjianyun.canteen_ops.weekly_settlement import install_fields
    install_fields()
    for key, fieldname in (("workflow_states", "workflow_state_name"), ("workflow_actions", "workflow_action_name")):
        for row in bundle[key]:
            if not frappe.db.exists(row["doctype"], row[fieldname]):
                frappe.get_doc(row).insert()
    if not workflow:
        workflow = frappe.get_doc(definition).insert()
    elif {r.state for r in workflow.states} == {r["state"] for r in definition["states"]}:
        # A repeat deployment must not reset administrator edits to roles, rules or layout.
        return workflow.name
    else:
        workflow.update(definition)
        workflow.save()
    frappe.clear_cache(doctype=dt)
    return workflow.name
