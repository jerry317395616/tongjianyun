"""Review and release standard recipes from Tongjianyun, scoped to the selected company."""

import hashlib
import json

import frappe
from erpnext import get_default_company

from tongjianyun.business_admin import allowed_companies, is_business_admin
from tongjianyun.dish_library import _valid_production_item
from tongjianyun.dish_review import _batch_results
from tongjianyun.meal_planning import SLOT_FIELDS
from tongjianyun.standard_recipes import (
    AGE, ALLERGENS, APPROVERS, CATEGORY, DISH, MARKER, METHOD, NET_QTY, PENDING, PUBLISHED,
    REVIEW_ROLE, STATE, _authorized_publication,
)


_DISH_REVIEW_FIELDS = ("item_name", "disabled", "is_purchase_item", *SLOT_FIELDS.values())


def _dish_signature(item):
    # Publishing a sibling version can legitimately update Item.default_bom and modified.
    values = [str(item.get(field) or "") for field in _DISH_REVIEW_FIELDS]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _access():
    roles = set(frappe.get_roles())
    local_admin = is_business_admin()
    native = not local_admin and (frappe.session.user == "Administrator" or bool(roles & APPROVERS)) and (
        frappe.has_permission("BOM", "submit") and frappe.has_permission("Item", "read")
    )
    scoped = set()
    if local_admin:
        scoped = allowed_companies()
    elif REVIEW_ROLE in roles:
        scoped = set(frappe.get_all("User Permission", filters={
            "user": frappe.session.user, "allow": "Company", "apply_to_all_doctypes": 1,
        }, pluck="for_value"))
    if not native and not local_admin and REVIEW_ROLE not in roles:
        frappe.throw("当前账号没有标准配方审核权限。", frappe.PermissionError)
    if not native and not scoped:
        return [], set()
    filters = {"is_group": 0}
    if not native:
        filters["name"] = ["in", sorted(scoped)]
    companies = frappe.get_list("Company", filters=filters, pluck="name", order_by="name", limit_page_length=0)
    return companies, scoped.intersection(companies)


@frappe.whitelist(methods=["GET", "POST"])
def review_queue(company=None, state=PENDING):
    companies, scoped = _access()
    if company and company not in companies:
        frappe.throw("无权审核所选园所的配方。", frappe.PermissionError)
    if state not in (PENDING, PUBLISHED):
        frappe.throw("无效的审核状态。")
    if not company:
        default = get_default_company()
        company = default if default in companies else (companies[0] if len(companies) == 1 else None)
    result = dict(companies=companies, company=company, recipes=[])
    if not company:
        return result

    lookup = frappe.get_all if company in scoped else frappe.get_list
    conditions = {"company": company, MARKER: 1, "docstatus": 0, STATE: PENDING}
    if state == PUBLISHED:
        conditions.update(docstatus=1, is_active=1)
        conditions.pop(STATE)
    recipes = lookup("BOM", filters=conditions, fields=["name", "item", "modified", AGE, CATEGORY,
                     METHOD, ALLERGENS], order_by="item, creation, name", limit_page_length=0)
    if not recipes:
        return result
    dishes = {d.name: d for d in lookup("Item", filters={
        DISH: 1, "name": ["in", sorted({r.item for r in recipes})]},
        fields=["name", *_DISH_REVIEW_FIELDS], limit_page_length=0)}
    by_name = {}
    for r in recipes:
        dish = dishes.get(r.item)
        if not dish or (company not in scoped and not frappe.has_permission("BOM", "read", doc=r.name)):
            continue
        row = dict(name=r.name, dish=r.item, label=dish.item_name, modified=str(r.modified),
                   dish_signature=_dish_signature(dish), age=r.get(AGE), category=r.get(CATEGORY),
                   meals=[slot for slot, field in SLOT_FIELDS.items() if dish.get(field)],
                   method=r.get(METHOD), allergens=r.get(ALLERGENS), ingredients=[], state=state)
        by_name[r.name] = row
    if by_name:
        for line in frappe.get_all("BOM Item", filters={"parenttype": "BOM", "parentfield": "items",
                                   "parent": ["in", list(by_name)]},
                                   fields=["parent", "item_name", "item_code", "qty", NET_QTY, "uom"],
                                   order_by="parent, idx", limit_page_length=0):
            by_name[line.parent]["ingredients"].append(dict(label=line.item_name or line.item_code,
                                                    gross=line.qty, net=line.get(NET_QTY), uom=line.uom))
    result["recipes"] = sorted(by_name.values(), key=lambda r: (r["label"], r["name"]))
    return result


@frappe.whitelist(methods=["POST"])
def publish_batch(company: str, choices: list | str):
    companies, scoped = _access()
    if company not in companies:
        frappe.throw("无权审核所选园所的配方。", frappe.PermissionError)
    return _batch_results(company, choices, lambda org, choice: _publish_one(org, choice, org in scoped),
                          "记录不存在或无发布权限", required=("name", "dish", "modified", "dish_signature"))


def _publish_one(company, choice, scoped):
    if scoped and not frappe.db.exists("BOM", {
        "name": choice["name"], "item": choice["dish"], "company": company, MARKER: 1,
    }):
        return "failed", "本园没有这份标准菜品配方，或菜品与版本不匹配"
    # Both the review and send actions lock the dish first and then the named recipe.
    item = frappe.get_doc("Item", choice["dish"], for_update=True)
    bom = frappe.get_doc("BOM", choice["name"], for_update=True)
    if not item.get(DISH) or not bom.get(MARKER) or (bom.item, bom.company) != (item.name, company):
        return "failed", "菜品、配方或所属园所不匹配"
    if not scoped:
        item.check_permission("read")
        bom.check_permission("read")
        bom.check_permission("submit")
    if bom.docstatus == 1:
        return "skipped", "此前已发布"
    if bom.docstatus != 0 or bom.get(STATE) != PENDING:
        return "failed", "配方已不在待审核状态，请刷新列表"
    if str(bom.modified) != choice["modified"] or _dish_signature(item) != choice["dish_signature"]:
        return "failed", "菜品或配方已更新，请重新核对"
    if not _valid_production_item(item) or not bom.is_active:
        return "failed", "请先启用自制菜品和配方"
    if not bom.get(CATEGORY):
        return "failed", "配方缺少菜品分类"
    if scoped:
        # The dedicated role can publish this stored recipe only. No client-provided BOM
        # fields, generic BOM permissions or change of acting user are involved.
        token = _authorized_publication.set(bom)
        try:
            bom.flags.ignore_permissions = True
            bom.submit()
        finally:
            _authorized_publication.reset(token)
    else:
        bom.submit()
    return "published", ""
