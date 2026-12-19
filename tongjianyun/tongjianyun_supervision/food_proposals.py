"""School applications route through independent review before a shared Item can be created."""

import json

import frappe
from frappe.utils import now_datetime

from tongjianyun import food_nutrition as nutrients, ingredient_library as lib
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.nutrition_math import NUTRIENTS, number, mass_in_grams
from tongjianyun.tongjianyun_supervision import (
    directory,
    food_library as library,
    food_scope as access,
    regional_board as board,
)

NEW, UPDATE = "新增食材", "营养修订"
PENDING, READY, DONE = "待审核", "待入库", "已入库"
REQUIRED = ("energy", "protein", "fat", "carbohydrate")


def history(action, note):
    return dict(
        action=action, by=frappe.session.user, at=str(now_datetime()), note=note
    )


def check_unique(title, aliases="", exclude=None, skip=None):
    keys = {lib.name_key(title), *lib.aliases_for(aliases)}
    require("" not in keys, "请填写有效的食材名称。")
    for row in board._rows("Item", {lib.MARKER: 1}, f"name item_name {lib.ALIASES}"):
        if row.name != exclude and keys.intersection(
            {lib.name_key(row.item_name), *lib.aliases_for(row.get(lib.ALIASES))}
        ):
            frappe.throw("已存在同名食材或别名，请核对已有档案及学校使用范围。")
    for row in board._rows(
        access.REQUEST,
        dict(stage=["in", [PENDING, READY]], operation=NEW),
        "name food_name payload",
    ):
        if row.name != skip and keys.intersection(
            {
                lib.name_key(row.food_name),
                *lib.aliases_for(json.loads(row.payload).get("aliases")),
            }
        ):
            frappe.throw("该食材或别名已在申请中，请勿重复提交。")


def _values(values, existing=None):
    require(
        isinstance(values, dict) and not set(values) - set(NUTRIENTS),
        "请核对营养指标。",
    )
    clean = {}
    for key, (label, unit) in NUTRIENTS.items():
        raw = values.get(key)
        if raw is None or raw == "":
            require(
                not existing or existing.get(key) in (None, ""),
                f"请保留已有的{label}数值。",
            )
            continue
        val = number(raw)
        require(
            val is not None
            and 0 <= val <= 100000000
            and val.as_tuple().exponent >= -12
            and (unit != "g" or val <= 100),
            f"请核对每100克可食部的{label}（{unit}）。",
        )
        clean[key] = format(val, "f")
    require(
        all(key in clean for key in REQUIRED),
        "请至少补齐能量、蛋白质、脂肪、碳水化合物，未知指标请勿填零。",
    )
    return clean


def _composition(data, previous=None):
    return dict(
        source=library.text(data.get("source"), "营养来源", 500, True),
        values=_values(data.get("values"), previous),
        previous=previous.name if previous else "",
    )


def _validate_new(data):
    unit, group = data.get("unit"), data.get("group")
    require(
        isinstance(unit, str)
        and mass_in_grams(unit)
        and frappe.db.exists("UOM", dict(name=unit, enabled=1, must_be_whole_number=0)),
        "请选择可换算为克、支持小数的库存单位。",
    )
    require(group in lib.ingredient_groups(), "请选择标准食材的明细分类。")
    return dict(
        group=group,
        unit=unit,
        aliases=library.text(data.get("aliases"), "别名", 500),
        details=library.details(data.get("details", {})),
    )


def _actions(r, rights, admin, local):
    user = frappe.session.user
    if r.stage == PENDING:
        if user == r.submitted_by:
            return ["撤回"]
        if not local and "food_review" in rights:
            return ["驳回", "审核通过"]
    if r.stage == READY and admin and r.reviewer and r.reviewer != r.submitted_by:
        return ["退回", "确认入库"]
    return []


def listing(company, rights, admin, local):
    if not local and "food_nutrition" not in rights:
        return []
    filters = dict(company=company)
    if local:
        filters["submitted_by"] = frappe.session.user
    fields = "name company operation food_name item_code stage submitted_by reviewer payload history modified creation"
    result = []
    for r in board._rows(access.REQUEST, filters, fields):
        if r.company != company or (local and r.submitted_by != frappe.session.user):
            continue
        changes = json.loads(r.history)
        if local:
            changes = [
                dict(action=h["action"], at=h["at"], note=h["note"]) for h in changes
            ]
        result.append(
            dict(
                id=r.name,
                operation=r.operation,
                title=r.food_name,
                code=r.item_code or "",
                state=r.stage,
                actions=_actions(r, rights, admin, local),
                payload=json.loads(r.payload),
                history=changes,
                version=library.version(r),
                created=str(r.creation),
            )
        )
    return result[::-1]


@frappe.whitelist(methods=["POST"])
def request(data, local=0):
    directory._locked()
    data = directory._object(data)
    local = str(local) == "1"
    schools, admin = access.scope(local)
    co = data.get("company")
    access.eligible(schools, co, "foods" if local else "food_nutrition")
    reason = library.text(data.get("reason"), "申请原因", 300, True)
    kind = data.get("operation")
    require(kind in (NEW, UPDATE), "请核对申请类型。")
    code = ""
    if kind == NEW:
        title = library.text(data.get("title"), "食材名称", 120, True)
        body = _validate_new(data)
        check_unique(title, body["aliases"])
    else:
        permission(not local)
        code = data.get("code")
        item = library._item(code, co, admin)
        require(item["enabled"], "请选择本校可用食材。")
        title = item["title"]
        require(
            not frappe.db.exists(
                access.REQUEST, dict(item_code=code, stage=["in", [PENDING, READY]])
            ),
            "该食材已有营养修订在办理。",
        )
        previous = nutrients.approved_profiles([code]).get(code)
        body = _composition(data, previous)
        require(
            data.get("previous", "") == body["previous"], "营养版本已变化，请重新核对。"
        )
    body["reason"] = reason
    doc = frappe.get_doc(
        dict(
            doctype=access.REQUEST,
            company=co,
            operation=kind,
            food_name=title,
            item_code=code,
            submitted_by=frappe.session.user,
            stage=PENDING,
            payload=json.dumps(body, ensure_ascii=False),
            history=json.dumps([history("提交申请", reason)], ensure_ascii=False),
        )
    )
    doc.insert(ignore_permissions=True)
    directory._event("提交食材申请", doc.name, kind, co)
    return doc.name


def _publish(doc, body):
    # Only application administrators can publish a global reference. There is no general Item write grant.
    if doc.operation == NEW:
        _validate_new(body)
        check_unique(doc.food_name, body["aliases"], skip=doc.name)
        food = frappe.get_doc(
            dict(
                doctype="Item",
                item_name=doc.food_name,
                item_group=body["group"],
                stock_uom=body["unit"],
                is_stock_item=1,
                is_purchase_item=1,
                is_sales_item=0,
                include_item_in_manufacturing=1,
                **{lib.MARKER: 1, lib.ALIASES: body["aliases"]},
            )
        )
        food.insert()
        doc.item_code = food.name
        library.save_setting(
            "",
            food.name,
            None,
            use_state="指定学校",
            details=json.dumps(body["details"], ensure_ascii=False),
        )
        library.save_setting(doc.company, food.name, None, use_state="启用")
    else:
        food = frappe.get_doc("Item", doc.item_code, for_update=True)
        require(
            food.item_name == doc.food_name
            and food.get(lib.MARKER)
            and not food.disabled,
            "食材已变动，请退回后重新核对。",
        )
        access.require_available([doc.company], [doc.item_code])
    previous = nutrients.approved_profiles([doc.item_code]).get(doc.item_code)
    require(
        (previous.name if previous else "") == body["previous"],
        "营养档案已变化，请退回后重新核对。",
    )
    require(
        not frappe.db.exists(
            nutrients.PROFILE, dict(item_code=doc.item_code, docstatus=0)
        ),
        "该食材已有待审营养草稿，请先处理原草稿。",
    )
    clean = _values(body["values"], previous)
    estimates = list(previous.estimates.values()) if previous else []
    profile = frappe.get_doc(
        dict(
            doctype=nutrients.PROFILE,
            item_code=doc.item_code,
            source_reference=body["source"],
            source_nutrients=json.dumps(estimates, ensure_ascii=False),
            **clean,
        )
    )
    profile.insert()
    profile.submit()
    body["published_profile"] = profile.name


@frappe.whitelist(methods=["POST"])
def decide(data, local=0):
    directory._locked()
    data = directory._object(data)
    local = str(local) == "1"
    schools, admin = access.scope(local)
    co = data.get("company")
    access.eligible(schools, co)
    name = library.text(data.get("id"), "申请单号", 140, True)
    permission(frappe.db.exists(access.REQUEST, dict(name=name, company=co)))
    doc = frappe.get_doc(access.REQUEST, name, for_update=True)
    action = data.get("action")
    permission(
        doc.company == co
        and action in _actions(doc, schools[co]["rights"], admin, local)
    )
    library.check_version(doc, data.get("version"))
    note = library.text(data.get("note"), "审核意见", 300, action in ("退回", "驳回"))
    body = json.loads(doc.payload)
    if action == "审核通过":
        if doc.operation == NEW:
            check_unique(doc.food_name, body["aliases"], skip=name)
            body.update(_composition(data))
        doc.stage = READY
        doc.reviewer = frappe.session.user
    elif action == "确认入库":
        _publish(doc, body)
        doc.stage = DONE
    else:
        doc.stage = "已撤回" if action == "撤回" else "已驳回"
    doc.payload = json.dumps(body, ensure_ascii=False)
    doc.history = json.dumps(
        [*json.loads(doc.history), history(action, note)], ensure_ascii=False
    )
    doc.save(ignore_permissions=True)
    directory._event("食材申请" + action, name, doc.operation, co)
    return doc.stage
