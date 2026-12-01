"""Company-scoped review of the standard recipes shown on the dish list."""

import frappe
from erpnext import get_default_company

from tongjianyun.dish_library import _can_select_company, _require, _valid_production_item, _visible
from tongjianyun.standard_recipes import (
    AGE, CATEGORY, DISH, DISH_DEFAULT_AGE, DRAFT, MARKER, PENDING, PUBLISHED, STATE, set_review_pending,
)


@frappe.whitelist(methods=["GET", "POST"])
def catalog(company: str | None = None):
    _require("Item")
    _require("BOM")
    companies = frappe.get_list("Company", filters={"is_group": 0}, pluck="name", order_by="name", limit_page_length=0)
    if company and company not in companies:
        frappe.throw("无法查看所选园所。", frappe.PermissionError)
    if not company:
        default = get_default_company()
        company = default if default in companies else (companies[0] if len(companies) == 1 else None)
    dishes = {}
    if company:
        items = frappe.get_list("Item", filters={DISH: 1}, fields=["name", "item_name", DISH_DEFAULT_AGE,
                                "disabled", "is_purchase_item"], limit_page_length=0)
        dishes = {i.name: dict(name=i.name, label=i.item_name, age=i.get(DISH_DEFAULT_AGE), versions=[],
                               enabled=_valid_production_item(i)) for i in items}
        recipes = frappe.get_list("BOM", filters={MARKER: 1, "company": company},
                                  fields=["name", "item", "docstatus", "is_active", "modified", AGE, STATE, CATEGORY],
                                  order_by="item, creation desc, name", limit_page_length=0)
        for r in recipes:
            dish = dishes.get(r.item)
            if not dish:
                continue
            if r.docstatus == 2 or (r.docstatus == 1 and not r.is_active):
                dish["history"] = True
                continue
            state = PUBLISHED if r.docstatus == 1 else (r.get(STATE) or DRAFT)
            reason = ""
            if state == DRAFT:
                if not dish["enabled"]:
                    reason = "菜品已停用或非自制"
                elif not r.get(CATEGORY):
                    reason = "请先填写配方分类"
                elif not frappe.has_permission("BOM", "write", doc=r.name):
                    reason = "无送审权限"
            dish["versions"].append(dict(name=r.name, age=r.get(AGE), state=state, modified=str(r.modified),
                                         ready=state == DRAFT and not reason, reason=reason))
    return dict(company=company, companies=companies, dishes=list(dishes.values()))


@frappe.whitelist(methods=["POST"])
def submit_batch(company: str, choices: list | str):
    _require("Item")
    _require("BOM")
    if not company or not _can_select_company(company):
        frappe.throw("无法查看所选园所。", frappe.PermissionError)
    return _batch_results(company, choices, _submit_one, "记录不存在或无送审权限")


def _batch_results(company, choices, process, denied, required=("name", "dish", "modified")):
    choices = frappe.parse_json(choices)
    if not isinstance(choices, list) or not choices or len(choices) > 25 or any(
        not isinstance(c, dict) or not all(isinstance(c.get(k), str) and c[k] for k in required)
        for c in choices
    ):
        frappe.throw("请选择 1 至 25 份有效配方。")
    if len({c["name"] for c in choices}) != len(choices):
        frappe.throw("本次选择包含重复配方。")

    results = []
    # Lock in the same order for overlapping batches. Isolate ordinary validation failures by recipe.
    for choice in sorted(choices, key=lambda c: (c["dish"], c["name"])):
        frappe.db.savepoint("dish_review_row")
        messages = len(frappe.local.message_log or [])
        try:
            result = process(company, choice)
        except (frappe.PermissionError, frappe.DoesNotExistError):
            frappe.db.rollback(save_point="dish_review_row")
            result = ("failed", denied)
        except frappe.ValidationError as exc:
            frappe.db.rollback(save_point="dish_review_row")
            result = ("failed", str(exc))
        finally:
            del frappe.local.message_log[messages:]
        results.append(dict(name=choice["name"], status=result[0], reason=result[1]))
    return results


def _submit_one(company, choice):
    item = _visible("Item", choice["dish"], lock=True)
    bom = _visible("BOM", choice["name"], lock=True)
    bom.check_permission("write")
    if not item.get(DISH) or not bom.get(MARKER) or (bom.item, bom.company) != (item.name, company):
        return "failed", "菜品、配方或所属园所不匹配"
    if bom.docstatus == 0 and bom.get(STATE) == PENDING:
        return "skipped", "已在待审核列表"
    if bom.docstatus != 0 or (bom.get(STATE) or DRAFT) != DRAFT:
        return "skipped", "已不处于配方草稿状态"
    if str(bom.modified) != choice["modified"]:
        return "failed", "配方已修改，请重新核对后送审"
    if not _valid_production_item(item):
        return "failed", "菜品已停用或非自制"
    set_review_pending(bom.name, 1)
    return "submitted", ""
