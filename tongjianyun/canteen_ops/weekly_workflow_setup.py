"""Provision the packaged native weekly workflow and its application-owned permissions."""
import hashlib
import json
from pathlib import Path

import frappe

from tongjianyun.business_roles import ADMIN, BUYER, FINANCE, KITCHEN, RECEIVER, STOCK

STAGE_ROLES = {FINANCE, KITCHEN, RECEIVER, STOCK}


def sync_admin_transitions():
    """Mirror only known internal actions, preserving their conditions and independent sign-off."""
    definition = _definition()["workflow"]
    name = definition["workflow_name"]
    if not frappe.db.exists("Workflow", name):
        return
    workflow = frappe.get_doc("Workflow", name, for_update=True)
    if workflow.document_type != "Tongjianyun Weekly Meal Service":
        frappe.throw("请核对本周供餐工作流的单据类型。")
    keys = ("state", "action", "next_state")
    configured = {tuple(row[k] for k in keys): row["allowed"] for row in definition["transitions"]}
    present = {tuple(row.get(k) for k in keys) for row in workflow.transitions if row.allowed == ADMIN}
    changed = False
    for row in list(workflow.transitions):
        key = tuple(row.get(k) for k in keys)
        if key in present or not row.allowed or configured.get(key) != row.allowed:
            continue
        copy = frappe.copy_doc(row, ignore_no_copy=True)
        copy.allowed = ADMIN
        # Administrator already receives every original edge through Frappe.
        guard = 'frappe.session.user != "Administrator"'
        copy.condition = f"{guard} and ({row.condition})" if row.condition else guard
        copy.workflow_builder_id = frappe.generate_hash(length=12)
        workflow.append("transitions", copy)
        present.add(key)
        changed = True
    if changed:
        workflow.save()
        frappe.clear_cache(doctype=workflow.document_type)


def _definition():
    return json.loads(Path(__file__).with_name("weekly_meal_workflow.json").read_text(encoding="utf-8"))


def install_weekly_workflow():
    """Enable the bundled workflow on the first installation of a clean meal workspace."""
    return ensure_weekly_workflow(activate_new=True)


def ensure_weekly_workflow(*, activate_new=False):
    """Seed a missing workflow and preserve site-managed definitions and activation."""
    frappe.only_for("System Manager")
    bundle = _definition()
    name = bundle["workflow"]["workflow_name"]
    target = bundle["target_doctype"]["name"]
    existing_type = frappe.db.get_value("Workflow", name, "document_type")
    if existing_type is None:
        if activate_new and _can_activate_new_workflow(target):
            bundle["workflow"]["is_active"] = 1
        return _install(bundle)
    if existing_type != target:
        frappe.throw("同名工作流已用于其他单据类型，请核对「本周供餐」配置。")
    sync_weekly_access()
    _upgrade_packaged_graph(bundle)
    _sync_stage_roles(bundle)
    return name


def _sync_stage_roles(bundle):
    """Reassign the shipped actions and state editors without replacing the site graph."""
    definition = bundle["workflow"]
    workflow = frappe.get_doc("Workflow", definition["workflow_name"], for_update=True)
    changed = False
    for table, role_field, identity in (
        ("states", "allow_edit", ("state",)),
        ("transitions", "allowed", ("state", "action", "next_state")),
    ):
        configured = {tuple(row[key] for key in identity): row[role_field]
                      for row in definition[table] if row[role_field] in STAGE_ROLES}
        for row in workflow.get(table):
            role = configured.get(tuple(row.get(key) for key in identity))
            if role and row.get(role_field) == BUYER:
                row.set(role_field, role)
                changed = True
    if changed:
        workflow.save()
        frappe.clear_cache(doctype=workflow.document_type)


def _can_activate_new_workflow(target):
    if frappe.db.exists("Workflow", {"document_type": target, "is_active": 1}):
        return False
    return not any(frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, {"docstatus": ("<", 2)})
                   for doctype in (target, "Meal Planning Week"))



def _upgrade_packaged_graph(bundle):
    """Patch the packaged graph in place. Keep local workflows and the activation choice."""
    definition = bundle["workflow"]
    workflow = frappe.get_doc("Workflow", definition["workflow_name"], for_update=True)
    if any(row.action == "复核修订周的供餐记录" for row in workflow.transitions):
        return
    has_menu_stage = any(row.state == "周食谱编排中" for row in workflow.states)
    fields = (("states", ("state","doc_status","allow_edit","workflow_builder_id","update_field","update_value")),
              ("transitions", ("state","action","next_state","allowed","condition","allow_self_approval","workflow_builder_id","transition_tasks")))
    rows = [[tuple(str(r.get(k) if r.get(k) is not None else "") for k in keys) for r in workflow.get(table)] for table, keys in fields]
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    layout = hashlib.sha256(json.dumps(json.loads(workflow.workflow_data or "[]"), sort_keys=True).encode()).hexdigest()
    packaged = {
        ("3af639838886dff8be1e7e826964b2f7bad76c15b653e62682f8197e7bc3df9f", "775af06d3f3ebb5921f7ed7a8265b80f71f05772c41a2c0292b747ab8a171c00"),
        # Version 4 was shipped with the original canvas and with its builder-normalized layout.
        ("1a4ff24cf5935d3ebebbda8beb1b8dbfc902d762ce57b893456f2d1437b537a7", "f992b9e5bf0c4eb24dee64ae3651fe468a0648a16e5ace7a5079013c945f9835"),
        ("1a4ff24cf5935d3ebebbda8beb1b8dbfc902d762ce57b893456f2d1437b537a7", "8fb4fb8a708a4b03dadacc76979528786ba515922d9c401b16e8b60e09ab3d30"),
    }
    if (digest, layout) not in packaged:
        return
    for table, key in (("workflow_states","workflow_state_name"),("workflow_actions","workflow_action_name")):
        for row in bundle[table]:
            if not frappe.db.exists(row["doctype"], row[key]):
                frappe.get_doc(row).insert()
    for table, _ in fields:
        existing = {r.workflow_builder_id: r for r in workflow.get(table)}
        for index, row in enumerate(definition[table], 1):
            target = existing.get(row["workflow_builder_id"])
            if target:
                # Preserve site messages, notifications and optional settings.
                for key in ("allow_edit","next_state","action","allowed","condition"):
                    if key in row:
                        target.set(key, row[key])
            else:
                target = workflow.append(table, row)
            target.idx = index
        workflow.get(table).sort(key=lambda r: r.idx)
    workflow.workflow_data = definition["workflow_data"]
    workflow.save()
    if has_menu_stage:
        frappe.clear_cache(doctype=workflow.document_type)
        return
    from tongjianyun.canteen_ops.task_menus import WeekMenus
    from frappe.utils import getdate
    dt = workflow.document_type
    for row in frappe.get_all(dt, filters={"workflow_state":"待食谱审核","docstatus":0},
                              fields=["name","term_project","company","canteen","week_start"]):
        if not frappe.db.get_value("Tongjianyun Meal Term Project", row.term_project, "separate_week_tasks"):
            continue
        monday = getdate(row.week_start)
        menu, options = WeekMenus(row.company, [monday], lock=True).match(row.canteen, monday)
        if not options or (menu and menu.docstatus == 0 and not menu.review_pending):
            frappe.db.set_value(dt, row.name, "workflow_state", "周食谱编排中")
            frappe.get_doc(dt, row.name).add_comment("Info", "已根据本周食谱的送审状态转入周食谱编排。")
    frappe.clear_cache(doctype=dt)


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
    # A site with custom permissions ignores the installed DocType permissions.
    from frappe.permissions import add_permission
    for dt in ("Tongjianyun Canteen","Tongjianyun Meal Term Project"):
        if frappe.db.exists("Custom DocPerm", {"parent":dt}):
            for role in ("保健与食品安全员","园务负责人"):
                if not frappe.db.exists("Custom DocPerm", {"parent":dt,"role":role,"permlevel":0}):
                    add_permission(dt, role, ptype="read")
            frappe.clear_cache(doctype=dt)
    frappe.clear_cache(doctype=schema.name)


def install():
    """Run as Administrator with bench execute, before enabling the workflow."""
    frappe.only_for("System Manager")
    bundle = _definition()
    if frappe.db.exists("Workflow", {"document_type": bundle["target_doctype"]["name"], "is_active": 1}):
        frappe.throw("请在总工作流停用时更新定义。")
    if frappe.db.exists("Workflow", bundle["workflow"]["workflow_name"]):
        _upgrade_packaged_graph(bundle)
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
            target_v2 = [(r["state"], r["action"], r["next_state"], BUYER if r["allowed"] in STAGE_ROLES else r["allowed"], r.get("condition") or "",
                          int(r["allow_self_approval"])) for r in definition["transitions"][:12]]
            target_v2[0] = ("准备中", "开始园内供餐", "待食谱审核", "采购经办员",
                            'doc.service_mode in ("自主经营", "委托承包")', 1)
            target_v2[2] = ("待食谱审核", "核对已审核食谱", "待库存核对", "采购经办员", "doc.menu_ready == 1", 1)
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
