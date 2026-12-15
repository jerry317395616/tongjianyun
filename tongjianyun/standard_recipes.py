"""Tongjianyun's approval rules for standard meal BOMs."""
from contextvars import ContextVar

import frappe
from frappe import _
from frappe.utils import cint, flt

from tongjianyun.business_admin import can_manage, is_business_admin

MARKER = "custom_tjy_standard_recipe"
CATEGORY = "custom_tjy_recipe_category"
DISH = "custom_tjy_standard_dish"
DISH_CATEGORY = "custom_tjy_dish_category"
DISH_DEFAULT_AGE = "custom_tjy_dish_default_age"
CATEGORIES = ("主食", "荤菜", "素菜", "汤羹", "点心", "水果", "饮品", "其他")
REPLACES = "custom_tjy_recipe_previous_version"
AGE = "custom_tjy_recipe_age"
ALLERGENS = "custom_tjy_recipe_allergens"
METHOD = "custom_tjy_recipe_method"
STATE = "custom_tjy_recipe_state"
NET_QTY = "custom_tjy_recipe_net_qty"
GUIDE_REFERENCE_PREFIX = "TJY-GUIDE-REF-"
GUIDE_NOTE = "custom_tjy_guide_recipe_note"

DRAFT, PENDING, PUBLISHED = "草稿", "待审核", "已发布"
APPROVERS = {"Manufacturing Manager", "System Manager", "园务负责人", "童健云管理员"}
REVIEW_ROLE = "园务负责人"
_authorized_publication = ContextVar("tjy_authorized_recipe_publication", default=None)


def default_new_recipe_age(doc, method=None):
    if (doc.get(MARKER) and doc.item and not doc.get(AGE) and not doc.get(REPLACES)
            and not doc.flags.get("tjy_skip_default_age")):
        dish = frappe.get_cached_doc("Item", doc.item)
        if dish.get(DISH) and dish.get(DISH_DEFAULT_AGE):
            doc.set(AGE, dish.get(DISH_DEFAULT_AGE))


def validate_recipe(doc, method=None):
    if not doc.get(MARKER):
        return
    if flt(doc.quantity) != 1:
        frappe.throw(_("标准菜品的 BOM 产出数量必须是 1 份。"))
    dish = frappe.db.get_value("Item", doc.item, ["disabled", "is_purchase_item"], as_dict=True)
    if not dish or dish.disabled or dish.is_purchase_item:
        frappe.throw(_("请选择启用的自制菜品作为成品物料。"))
    previous = doc.get_doc_before_save()
    source = doc.get(REPLACES)
    if previous and source != previous.get(REPLACES):
        frappe.throw(_("配方来源在建立版本时确定。"))
    if source:
        if not previous:
            frappe.has_permission("BOM", "read", doc=source, throw=True)
        origin = frappe.db.get_value(
            "BOM", source, ["item", "company", "docstatus", MARKER], as_dict=True,
        )
        if not origin or not origin.get(MARKER) or origin.docstatus != 1 or (
            origin.item, origin.company
        ) != (doc.item, doc.company):
            frappe.throw(_("新版配方的菜品、所属机构必须与来源版本一致。"))
    for row in doc.items:
        net = flt(row.get(NET_QTY))
        if net < 0 or net > flt(row.qty):
            frappe.throw(_("第 {0} 行的可食净量必须在 0 与采购毛用量之间，且使用同一单位。").format(row.idx))


def save_draft(doc, method=None):
    previous = doc.get_doc_before_save()
    was_standard = previous and previous.get(MARKER)
    if not (doc.get(MARKER) or was_standard):
        return
    pending = was_standard and previous.get(STATE) == PENDING
    transition = doc.flags.get("tjy_recipe_review_transition")
    if transition == PENDING:
        _require_reviewed_ingredients(doc)
    if pending and transition != DRAFT:
        frappe.throw(_("请先撤回审核，再编辑配方。"))
    doc.set(STATE, (transition or DRAFT) if doc.get(MARKER) else None)


@frappe.whitelist(methods=["POST"])
def set_review_pending(name, pending):
    doc = frappe.get_doc("BOM", name, for_update=True)
    doc.check_permission("write")
    if not doc.get(MARKER) or doc.docstatus != 0:
        frappe.throw(_("只能对草稿中的标准菜品执行送审或撤回。"))
    target = PENDING if cint(pending) else DRAFT
    if doc.get(STATE) != target:
        if target == PENDING and not doc.get(CATEGORY):
            frappe.throw(_("请先填写菜品分类。"))
        doc.flags.tjy_recipe_review_transition = target
        doc.save()
    return {"state": doc.get(STATE)}


def _require_reviewed_ingredients(doc):
    from tongjianyun.food_reference_import import REFERENCE_FIELD

    codes = {row.item_code for row in doc.items if row.item_code}
    if codes and frappe.db.exists("Item", {"name": ["in", sorted(codes)], REFERENCE_FIELD: ["like", "tjy-guide:%"]}):
        frappe.throw(_("请将「待核对」食材换成本园实际使用的食材，核对单位和采购毛用量后再送审。"))


def publish_recipe(doc, method=None):
    previous = doc.get_doc_before_save()
    previously_standard = previous and previous.get(MARKER)
    if not doc.get(MARKER) and not previously_standard:
        return
    if is_business_admin() and not can_manage(doc.company):
        frappe.throw(_("该标准配方不在当前账号的园所范围内。"), frappe.PermissionError)
    if not (doc.get(MARKER) and previously_standard and previous.get(STATE) == PENDING):
        frappe.throw(_("标准菜品须先送审，再提交发布。"))
    if (frappe.session.user != "Administrator" and _authorized_publication.get() is not doc
            and APPROVERS.isdisjoint(frappe.get_roles())):
        frappe.throw(_("标准菜品须由有 BOM 提交权限的园务负责人、制造经理或系统管理员发布。"),
                     frappe.PermissionError)
    _require_reviewed_ingredients(doc)
    if not doc.is_active:
        frappe.throw(_("请先启用此配方再发布。"))
    if _recipe_values(doc) != _recipe_values(previous):
        frappe.throw(_("送审后配方内容不能变更。请撤回审核、保存修改后重新送审。"))
    doc.set(STATE, PUBLISHED)


def _recipe_values(doc):
    fields = ("company", "item", "quantity", "uom", CATEGORY, AGE, ALLERGENS, METHOD, REPLACES)
    materials = tuple(
        (row.item_code, flt(row.qty), row.uom, flt(row.conversion_factor), row.bom_no or "", flt(row.get(NET_QTY)))
        for row in doc.items
    )
    return tuple(doc.get(field) or "" for field in fields), materials
