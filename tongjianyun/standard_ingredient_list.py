"""The standard ingredient view over permission-scoped ERPNext Items."""

import csv
from io import StringIO

import frappe
from frappe.database.query import Engine
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, Sum
from frappe.utils import cint
from frappe.utils.csvutils import to_csv
from pypika.terms import Case, Criterion

from tongjianyun.dish_library import _visible
from tongjianyun.ingredient_library import ALIASES, MARKER, PROCUREMENT_POLICY
from tongjianyun.meal_procurement import POLICY_PURCHASE, POLICY_RECIPE, POLICY_WATER

FIELDS = ("name", "item_name", "item_group", "stock_uom", PROCUREMENT_POLICY, "disabled",
          "image", "modified", "modified_by")
FILTERS = {"group": "item_group", "uom": "stock_uom", "policy": PROCUREMENT_POLICY}
POLICIES = (POLICY_PURCHASE, POLICY_WATER, POLICY_RECIPE)
HEADERS = ("食材名称", "食材分类", "计量单位", "采购方式", "状态")
SIZES = (20, 50, 100)


def _base(fields):
    return Engine().get_query("Item", fields=fields, filters={MARKER: 1},
                              ignore_permissions=False, order_by=None)


def _filtered(fields, filters):
    args = frappe.parse_json(filters) if filters else {}
    if not isinstance(args, dict) or any(not isinstance(v, str) for v in args.values()):
        frappe.throw("请核对食材筛选条件。")
    status = args.get("status", "")
    if status not in ("", "enabled", "disabled"):
        frappe.throw("请选择有效的食材状态。")
    item = frappe.qb.DocType("Item")
    query = _base(fields)
    if search := args.get("search", "").strip()[:120]:
        term = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(Criterion.any(getattr(item, field).like(term)
                                          for field in ("item_name", "name", ALIASES)))
    if status:
        query = query.where(item.disabled == int(status == "disabled"))
    for key, field in FILTERS.items():
        if value := args.get(key):
            query = query.where(getattr(item, field) == value)
    return query


@frappe.whitelist(methods=["GET"])
def page(filters=None, start: int = 0, page_size: int = 20):
    frappe.has_permission("Item", "read", throw=True)
    item = frappe.qb.DocType("Item")
    catalog = _base(["name", "disabled", *FILTERS.values()]).as_("visible_ingredients")
    stats = frappe.qb.from_(catalog).select(
        Count(catalog.name).as_("total"),
        Coalesce(Sum(Case().when(catalog.disabled == 0, 1).else_(0)), 0).as_("enabled"),
        Count(catalog.item_group).distinct().as_("groups"),
    ).run(as_dict=True)[0]
    options = {
        key: frappe.qb.from_(catalog).select(getattr(catalog, field)).where(
            Coalesce(getattr(catalog, field), "") != ""
        ).distinct().orderby(getattr(catalog, field)).run(pluck=True)
        for key, field in FILTERS.items()
    }
    visible = _filtered(["name"], filters).as_("matching_ingredients")
    total = frappe.qb.from_(visible).select(Count(visible.name)).run(pluck=True)[0]
    size = page_size if page_size in SIZES else SIZES[0]
    start = min(max(0, start) // size * size, max(0, total - 1) // size * size)
    rows = _filtered(FIELDS, filters).orderby(item.modified, order=Order.desc).orderby(item.name).offset(
        start).limit(size).run(as_dict=True)
    for row in rows:
        editor = row.pop("modified_by", None)
        row.modified_by_name = (frappe.get_cached_value("User", editor, "full_name") or "") if editor else ""
    rights = {action: bool(frappe.has_permission("Item", action))
              for action in ("create", "write", "delete", "import", "export")}
    return dict(rows=rows, stats=stats, options=options, policies=POLICIES, rights=rights,
                total=total, start=start, page_size=size)


def _report_result(label, operation):
    frappe.db.savepoint("tjy_ingredient_action")
    messages = len(frappe.local.message_log or [])
    try:
        reason = operation()
        return dict(label=label, status="skipped" if reason else "done", reason=reason)
    except (frappe.PermissionError, frappe.DoesNotExistError):
        frappe.db.rollback(save_point="tjy_ingredient_action")
        return dict(label=label, status="failed", reason="记录不存在或无权操作。")
    except (frappe.ValidationError, frappe.LinkExistsError, frappe.DuplicateEntryError) as error:
        frappe.db.rollback(save_point="tjy_ingredient_action")
        return dict(label=label, status="failed", reason=frappe.utils.strip_html(str(error)))
    finally:
        if frappe.local.message_log:
            del frappe.local.message_log[messages:]


def _change_item(name, action, policy):
    item = _visible("Item", name, lock=True)
    if not item.get(MARKER):
        frappe.throw("请选择标准食材库中的食材。")
    if action == "delete":
        item.check_permission("delete")
        frappe.delete_doc("Item", item.name)
        return
    item.check_permission("write")
    field, value = (PROCUREMENT_POLICY, policy) if action == "policy" else ("disabled", int(action == "disable"))
    if item.get(field) == value:
        return "已处于目标状态"
    item.set(field, value)
    item.save()


@frappe.whitelist(methods=["POST"])
def apply(action: str, names, policy: str = ""):
    selected = frappe.parse_json(names)
    if (action not in ("enable", "disable", "policy", "delete")
            or action == "policy" and policy not in POLICIES
            or not isinstance(selected, list) or not 1 <= len(selected) <= max(SIZES)
            or any(not isinstance(name, str) or not name for name in selected)):
        frappe.throw("请核对食材操作和选择范围。")
    frappe.has_permission("Item", "read", throw=True)
    return [_report_result(name, lambda: _change_item(name, action, policy)) for name in sorted(set(selected))]


def _download(rows, title):
    frappe.response.update(type="download", filename=title + ".csv",
                           filecontent=("\ufeff" + to_csv(rows)).encode("utf-8"), display_content_as="attachment")


@frappe.whitelist(methods=["GET"])
def export_csv(filters=None):
    for permission in ("read", "export"):
        frappe.has_permission("Item", permission, throw=True)
    item = frappe.qb.DocType("Item")
    rows = _filtered(FIELDS, filters).orderby(item.item_name).orderby(item.name).run(as_dict=True)
    _download([HEADERS, *((row.item_name, row.item_group, row.stock_uom, row.get(PROCUREMENT_POLICY) or "",
                            "停用" if row.disabled else "启用") for row in rows)], "标准食材库")


@frappe.whitelist(methods=["GET"])
def import_template():
    for permission in ("create", "import"):
        frappe.has_permission("Item", permission, throw=True)
    _download([HEADERS], "标准食材导入模板")


def _import_item(label, group, uom, policy, status):
    if not all((label, group, uom)) or policy and policy not in POLICIES or status not in ("", "启用", "停用"):
        frappe.throw("请核对食材名称、分类、单位、采购方式和状态。")
    frappe.get_doc({"doctype": "Item", MARKER: 1, "item_name": label, "item_group": group,
                    "stock_uom": uom, PROCUREMENT_POLICY: policy or POLICY_PURCHASE,
                    "disabled": cint(status == "停用")}).insert()


@frappe.whitelist(methods=["POST"])
def import_csv(content: str):
    for permission in ("read", "create", "import"):
        frappe.has_permission("Item", permission, throw=True)
    if len(content) > 128_000:
        frappe.throw("CSV 文件过大，请分批导入。")
    try:
        reader = csv.reader(StringIO(content.removeprefix("\ufeff")), strict=True)
        header = tuple(value.strip() for value in next(reader, []))
        rows = [tuple(value.strip() for value in row) for row in reader if any(value.strip() for value in row)]
    except csv.Error:
        frappe.throw("CSV 格式有误，请使用标准食材导入模板。")
    if header != HEADERS or any(len(row) != len(HEADERS) for row in rows):
        frappe.throw("请使用标准食材导入模板，并保留全部列。")
    if not 1 <= len(rows) <= 100:
        frappe.throw("每个 CSV 请填写 1 至 100 条食材。")
    visible = _base(["item_name"]).as_("matching_names")
    known = set(frappe.qb.from_(visible).select(visible.item_name).where(
        visible.item_name.isin([row[0] for row in rows])).run(pluck=True))
    results = []
    for row in rows:
        label = row[0]
        if label in known:
            results.append(dict(label=label, status="skipped", reason="已有同名标准食材"))
            continue
        result = _report_result(label or "未命名食材", lambda: _import_item(*row))
        results.append(result)
        if result["status"] == "done":
            known.add(label)
    return results
