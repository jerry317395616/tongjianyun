"""Limit native ERP permissions of the Tongjianyun business administrator to meal records."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial

import frappe

from tongjianyun.business_admin import allowed_companies
from tongjianyun.business_roles import is_school_user
from tongjianyun.education_fees import FEE_CATEGORY, FEE_COMPANY, fee_item_write_allowed


EDIT = "read write create"
POST = "read write create submit cancel amend"
NATIVE_GRANTS = {
    "Item": EDIT,
    "BOM": POST,
    "Item Price": "read",
    "Production Plan": POST,
    "Material Request": POST,
    "Request for Quotation": POST,
    "Supplier Quotation": POST,
    "Purchase Order": POST,
    "Purchase Receipt": POST,
    "Purchase Invoice": POST,
    "Payment Entry": POST,
    "Journal Entry": POST,
    "Stock Entry": POST,
    "Project": EDIT,
    "Task": "read write",
    "Company": "read",
    "Warehouse": "read",
    "Department": "select",
    "Bin": "read",
    "Stock Ledger Entry": "read",
    "Supplier": EDIT,
    "Account": "read",
    "Cost Center": "read",
    "Fee Term": "read write create submit",
    "Fee Category": EDIT,
    "Grade Template": EDIT,
    "Course": EDIT,
    "Student Batch Name": EDIT,
    "Academic Year": EDIT,
    "Academic Term": EDIT,
}
_SOURCE = ContextVar("tjy_business_admin_creating_from", default=None)
_ORDER_TARGET = ContextVar("tjy_checked_purchase_target", default=None)
_RECEIPT_TARGET = ContextVar("tjy_checked_receipt_target", default=None)


@contextmanager
def mapping_order(target, request):
    """Bind exactly one empty ERPNext mapper target to a verified purchase request."""
    if (target.doctype != "Purchase Order" or not target.is_new() or target.items
            or request.doctype != "Material Request" or request.docstatus != 1
            or not request.name or not request.items or not target.custom_meal_week
            or request.company != target.company or request.material_request_type != "Purchase"):
        raise ValueError("Unexpected order mapping")
    request.check_permission("read")
    token = _ORDER_TARGET.set((target, request.name, request.company, target.custom_meal_week))
    try:
        yield
    finally:
        _ORDER_TARGET.reset(token)


@contextmanager
def mapping_receipt(target, order):
    """Authorize only the matching empty mapper target, before row-level proof exists."""
    if (target.doctype != "Purchase Receipt" or not target.is_new() or target.items
            or order.doctype != "Purchase Order" or order.docstatus != 1 or not order.custom_meal_week
            or not order.name or not order.items or not order.supplier
            or order.company != target.company or order.supplier != target.supplier):
        raise ValueError("Unexpected receipt mapping")
    order.check_permission("read")
    token = _RECEIPT_TARGET.set((target, order.name, order.company, order.supplier))
    try:
        yield
    finally:
        _RECEIPT_TARGET.reset(token)


_INVOICE_TARGET = ContextVar("tjy_invoice_target", default=None)


@contextmanager
def mapping_invoice(target, receipt):
    if (target.doctype != "Purchase Invoice" or not target.is_new() or target.items
            or receipt.doctype != "Purchase Receipt" or receipt.docstatus != 1 or receipt.is_return
            or not receipt.name or not receipt.supplier or receipt.company != target.company
            or receipt.supplier != target.supplier):
        raise ValueError("Unexpected invoice mapping")
    receipt.check_permission("read")
    token = _INVOICE_TARGET.set((target, receipt.name, receipt.company, receipt.supplier))
    try:
        yield
    finally:
        _INVOICE_TARGET.reset(token)


_SOURCE_TYPES = {
    "Project": "Tongjianyun Meal Term Project",
    "Journal Entry": "Tongjianyun Canteen Finance Request",
}


@contextmanager
def from_source(source, target_type):
    """The authorized business generator has checked this source before constructing its native record."""
    if _SOURCE_TYPES.get(target_type) != source.doctype:
        raise ValueError("Unexpected business source")
    token = _SOURCE.set((target_type, source.company))
    try:
        yield
    finally:
        _SOURCE.reset(token)


def _literal(value):
    if isinstance(value, (bool, int)):
        return str(int(value))
    return "NULL" if value is None else frappe.db.escape(str(value), percent=False)


class Record:
    """The same policy operates on a stored row or the proposed values of a form."""

    def __init__(self, doctype, alias, doc=None):
        self.doctype, self.alias, self.doc = doctype, alias, doc

    def field(self, field):
        return (
            _literal(self.doc.get(field))
            if self.doc is not None
            else f"{self.alias}.`{field}`"
        )

    def every_row(self, field, child, columns, test, *, allow_empty=False):
        alias = "line_" + child.lower().replace(" ", "_")
        predicate = test(*(f"{alias}.`{col}`" for col in columns))
        if self.doc is not None:
            # Repeated ingredient/date lines often reference exactly the same upstream document.
            values = {
                tuple(row.get(col) for col in columns)
                for row in self.doc.get(field) or []
            }
            if not values:
                return "1=1" if allow_empty else "0=1"
            proposed = " UNION ALL ".join(
                "SELECT "
                + ", ".join(
                    f"{_literal(value)} AS `{col}`" for col, value in zip(columns, row)
                )
                for row in values
            )
            return f"NOT EXISTS (SELECT 1 FROM ({proposed}) {alias} WHERE COALESCE(({predicate}),0)=0)"
        lines = "`tab" + child + "`"
        base = (
            f" FROM {lines} {alias} WHERE {alias}.parent={self.field('name')} "
            f"AND {alias}.parenttype={_literal(self.doctype)} AND {alias}.parentfield={_literal(field)}"
        )
        valid = f"NOT EXISTS (SELECT 1{base} AND COALESCE(({predicate}),0)=0)"
        return valid if allow_empty else f"(EXISTS (SELECT 1{base}) AND {valid})"


def _exists(doctype, alias, predicate):
    return f"EXISTS (SELECT 1 FROM `tab{doctype}` {alias} WHERE {predicate})"


def _meal_item(code, dish_only=False):
    marked = "food.custom_tjy_standard_dish=1"
    if not dish_only:
        marked += " OR food.custom_tjy_standard_ingredient=1"
    return _exists("Item", "food", f"food.name={code} AND ({marked})")


def _week(link, company):
    return _exists(
        "Meal Planning Week", "wk", f"wk.name={link} AND wk.company={company}"
    )


def _plan(link, company):
    return _exists(
        "Production Plan",
        "plan",
        f"plan.name={link} AND plan.company={company} "
        f"AND {_business_proof('Production Plan', Record('Production Plan', 'plan'), 'plan.company')}",
    )


_MOBILE_TARGET = ContextVar("tjy_mobile_target", default=None)


@contextmanager
def mobile_target(doc, ctx):
    """Only the exact transient target constructed by the scoped mobile service."""
    if not doc.is_new() or doc.company != ctx.co or ctx.actor != frappe.session.user:
        frappe.throw("请核对移动作业所属学校。", frappe.PermissionError)
    token = _MOBILE_TARGET.set((doc, ctx.actor, ctx.co))
    try:
        yield
    finally:
        _MOBILE_TARGET.reset(token)


def _mobile_proof(row, company, kinds):
    """A stored mobile job is required. Warehouse membership alone never grants access."""
    if not frappe.db.table_exists("Tongjianyun Mobile Operation"):
        return "0=1"
    dt = row.doctype
    if dt == "Material Request":
        child, stores = "Material Request Item", ("warehouse",)
    else:
        child, stores = "Stock Entry Detail", ("s_warehouse", "t_warehouse")

    def valid(item, *warehouses):
        location = "COALESCE(" + ",".join(f"NULLIF({w},'')" for w in warehouses) + ",'')"
        rule = f"{location} IN (kitchen.raw_warehouse,kitchen.kitchen_warehouse)"
        if dt == "Stock Entry":
            src, dst = warehouses
            rule += (
                f" AND ((mobile.kind='in' AND COALESCE({src},'')='' AND {row.field('purpose')}='Material Receipt')"
                f" OR (mobile.kind='out' AND COALESCE({dst},'')='' AND {row.field('purpose')}='Material Issue'))"
            )
        return f"({rule} AND {_meal_item(item)})"

    lines = row.every_row("items", child, ("item_code", *stores), valid)
    return (
        "EXISTS (SELECT 1 FROM `tabTongjianyun Mobile Operation` mobile "
        "JOIN `tabTongjianyun Canteen` kitchen ON kitchen.name=mobile.canteen AND kitchen.company=mobile.company "
        f"WHERE mobile.company={company} AND mobile.record_type={_literal(dt)} "
        f"AND mobile.reference={row.field('name')} AND mobile.kind IN ({kinds}) AND {lines})"
    )


def _request_rows(row, company):
    def valid(item, plan, detail):
        return f"({_plan(plan, company)} AND {_matching_item('Material Request Plan Item', 'planline', plan, item, detail)})"

    planned = row.every_row(
        "items",
        "Material Request Item",
        ("item_code", "production_plan", "material_request_plan_item"),
        valid,
    )
    manual = _mobile_proof(row, company, "'request'")
    return f"({planned} OR {manual})"


def _request(link, company):
    rows = _request_rows(Record("Material Request", "mr"), "mr.company")
    return _exists(
        "Material Request",
        "mr",
        f"mr.name={link} AND mr.company={company} AND mr.material_request_type='Purchase' AND {rows}",
    )


def _matching_item(child, alias, parent, item, detail=None):
    clause = f"{alias}.parent={parent} AND {alias}.item_code={item}"
    if detail is not None:
        clause += f" AND {alias}.name={detail}"
    return _exists(child, alias, clause)


def _order_rows(row, company):
    def valid(item, req, detail):
        return (
            f"({_request(req, company)} AND "
            f"{_matching_item('Material Request Item', 'origin', req, item, detail)})"
        )

    return row.every_row(
        "items",
        "Purchase Order Item",
        ("item_code", "material_request", "material_request_item"),
        valid,
    )


def _order(link, company, supplier=None):
    party = f" AND po.supplier={supplier}" if supplier else ""
    return _exists(
        "Purchase Order",
        "po",
        f"po.name={link} AND po.company={company}{party} AND {_week('po.custom_meal_week', 'po.company')} "
        f"AND {_order_rows(Record('Purchase Order', 'po'), 'po.company')}",
    )


def _rfq_rows(row, company):
    direct = _order(row.field("custom_tjy_source_order"), company)

    def valid(item, req):
        # Mapped order inquiries can omit the request link. Verify that each item is on that order.
        order_item = _exists(
            "Purchase Order Item",
            "oi",
            f"oi.parent={row.field('custom_tjy_source_order')} "
            f"AND oi.parenttype='Purchase Order' AND oi.item_code={item}",
        )
        request_item = _matching_item("Material Request Item", "ri", req, item)
        return f"(({_request(req, company)} AND {request_item}) OR (({req} IS NULL OR {req}='') AND {direct} AND {order_item}))"

    return row.every_row(
        "items", "Request for Quotation Item", ("item_code", "material_request"), valid
    )


def _rfq(link, company, supplier):
    invited = _exists(
        "Request for Quotation Supplier",
        "who",
        "who.parent=rfq.name AND who.parenttype='Request for Quotation' "
        f"AND who.supplier={supplier}",
    )
    return _exists(
        "Request for Quotation",
        "rfq",
        f"rfq.name={link} AND rfq.company={company} AND {invited} "
        f"AND {_rfq_rows(Record('Request for Quotation', 'rfq'), 'rfq.company')}",
    )


def _warehouse(name, company):
    return _exists(
        "Tongjianyun Canteen",
        "can",
        f"can.company={company} AND {name} IN "
        "(can.raw_warehouse,can.kitchen_warehouse,can.quarantine_warehouse)",
    )


def _receiving(receipt, company, supplier):
    return _exists(
        "Tongjianyun Canteen Receiving",
        "rec",
        f"rec.purchase_receipt={receipt} AND rec.company={company} "
        f"AND rec.supplier={supplier} AND rec.docstatus=1",
    )


def _invoice_rows(row, company, supplier):
    def valid(item, receipt, detail, handover):
        served = _exists(
            "Tongjianyun Meal Delivery Handover",
            "handover",
            f"handover.name={handover} "
            f"AND handover.company={company} AND handover.supplier={supplier} AND handover.docstatus=1",
        )
        receipt_item = _matching_item(
            "Purchase Receipt Item", "pri", receipt, item, detail
        )
        return f"(({_receiving(receipt, company, supplier)} AND {receipt_item}) OR {served})"

    return row.every_row(
        "items",
        "Purchase Invoice Item",
        ("item_code", "purchase_receipt", "pr_detail", "custom_tjy_meal_handover"),
        valid,
    )


def _invoice(link, company, supplier):
    return _exists(
        "Purchase Invoice",
        "inv",
        f"inv.name={link} AND inv.company={company} AND inv.supplier={supplier} "
        f"AND {_invoice_rows(Record('Purchase Invoice', 'inv'), 'inv.company', 'inv.supplier')}",
    )


def _supplier(name, authorized):
    by_credential = _exists(
        "Tongjianyun Canteen Credential",
        "cred",
        f"cred.supplier={name} AND cred.company IN ({authorized})",
    )
    by_service = _exists(
        "Tongjianyun Canteen",
        "k",
        f"k.service_supplier={name} AND k.company IN ({authorized})",
    )
    by_account = _exists(
        "Party Account",
        "party",
        f"party.parenttype='Supplier' AND party.parent={name} AND party.company IN ({authorized})",
    )
    by_restriction = _exists(
        "Company Restriction",
        "org",
        f"org.parenttype='Supplier' AND org.parentfield='allowed_companies' AND org.parent={name} AND org.company IN ({authorized})",
    )
    return f"({by_credential} OR {by_service} OR {by_account} OR {by_restriction})"


def _supplier_write(row, companies):
    authorized = ",".join(map(_literal, sorted(companies)))

    def company_ok(company):
        return f"{company} IN ({authorized})"

    explicit = row.every_row(
        "allowed_companies", "Company Restriction", ("company",), company_ok
    )
    accounts = row.every_row(
        "accounts", "Party Account", ("company",), company_ok, allow_empty=True
    )
    affiliations = row.every_row(
        "companies",
        "Allowed To Transact With",
        ("company",),
        company_ok,
        allow_empty=True,
    )
    if row.doc is None:
        explicit = f"({explicit} AND {row.field('restrict_to_companies')}=1)"
    elif not row.doc.get("allowed_companies"):
        # Desk omits restricted-level fields. On edit has_permission already
        # checked the persisted restriction; the server restores it on save.
        if not row.doc.is_new():
            explicit = "1=1"
        elif row.doc.get("accounts"):
            explicit = row.every_row(
                "accounts", "Party Account", ("company",), company_ok
            )
        else:
            explicit = "1=1" if len(companies) == 1 else "0=1"
    name = row.field("name")
    other_credential = _exists(
        "Tongjianyun Canteen Credential",
        "other",
        f"other.supplier={name} AND other.company NOT IN ({authorized})",
    )
    other_canteen = _exists(
        "Tongjianyun Canteen",
        "other",
        f"other.service_supplier={name} AND other.company NOT IN ({authorized})",
    )
    return (
        f"({explicit} AND {accounts} AND {affiliations} AND NOT {other_credential} AND NOT {other_canteen} "
        f"AND COALESCE({row.field('is_internal_supplier')},0)=0 AND COALESCE({row.field('represents_company')},'')='')"
    )


def restrict_new_supplier(doc, method=None):
    if not is_school_user():
        return
    permitted = allowed_companies()
    if doc.is_new():
        chosen = {row.company for row in doc.get("allowed_companies") or []}
        chosen = chosen or {row.company for row in doc.get("accounts") or []}
        opening_company = (getattr(doc, "flags", None) or {}).get("tjy_opening_company")
        if not chosen and opening_company:
            chosen = {opening_company}
        if not chosen and len(permitted) == 1:
            chosen = permitted
        if not chosen or not chosen.issubset(permitted):
            frappe.throw(
                "请在供应商的会计科目中选择获授权的园所。", frappe.PermissionError
            )
        doc.set("allowed_companies", [{"company": value} for value in sorted(chosen)])
    else:
        previous = doc.get_doc_before_save() or frappe.get_doc("Supplier", doc.name)
        saved = previous.get("allowed_companies") or []
        if (
            not previous.get("restrict_to_companies")
            or not saved
            or not {row.company for row in saved}.issubset(permitted)
        ):
            frappe.throw(
                "此供应商不在本账号可维护的园所范围内。", frappe.PermissionError
            )
        doc.set("allowed_companies", saved)
    # ERPNext clears allowed_companies in validate when this native switch is off.
    # Set only these two controlled fields after Frappe restores higher-permlevel fields.
    doc.restrict_to_companies = 1


def _local(rule, row, companies, *, writable=False):
    f = row.field
    authorized = ",".join(map(_literal, sorted(companies)))
    company = f("company")
    if rule == "Item":
        meal = f"({f('custom_tjy_standard_dish')}=1 OR {f('custom_tjy_standard_ingredient')}=1)"
        if writable or not (frappe.db.has_column("Item", FEE_CATEGORY) and frappe.db.has_column("Fee Category", FEE_COMPANY)):
            return meal
        fee = _exists(
            "Fee Category", "fee",
            f"fee.name={f(FEE_CATEGORY)} AND fee.item={f('name')} AND fee.`{FEE_COMPANY}` IN ({authorized})",
        )
        return f"({meal} OR {fee})"
    if rule == "Fee Category":
        scoped = f"{f(FEE_COMPANY)} IN ({authorized})"
        return scoped if writable else f"({scoped} OR COALESCE({f(FEE_COMPANY)},'')='')"
    if rule == "Item Price":
        return (
            f"{_meal_item(f('item_code'))} AND {f('buying')}=1 AND COALESCE({f('customer')},'')='' "
            f"AND (COALESCE({f('supplier')},'')='' OR {_supplier(f('supplier'), authorized)})"
        )
    if rule == "Company":
        return f"{f('name')} IN ({authorized})"
    if rule == "Supplier":
        return (
            _supplier_write(row, companies)
            if writable
            else _supplier(f("name"), authorized)
        )
    if rule in ("Academic Year", "Academic Term") and not frappe.get_meta(rule).has_field("company"):
        return "1=0"
    predicate = _business_proof(rule, row, company)
    if rule == "Stock Entry":
        mobile = _mobile_proof(row, company, "'in','out'")
        predicate = f"({predicate}) OR ({mobile})"
    return f"({company} IN ({authorized}) AND ({predicate}))"


# Additional scoped records used by the office and academic roles. Do not
# implicitly add these rights to either of the two administration roles.
ADDITIONAL_SCOPES = ("Asset", "Asset Movement", "Asset Repair", "Student Applicant", "Admission Register")


def _business_proof(dt, row, company):
    f = row.field
    if dt in ("Account", "Cost Center", "Warehouse", "Department", "Fee Term", "Grade Template", "Course", "Student Batch Name",
              "Academic Year", "Academic Term"):
        return "1=1"
    if dt == "Asset Movement":
        return row.every_row("assets", "Asset Movement Item", ("asset",), lambda asset:
            _exists("Asset", "owned", f"owned.name={asset} AND owned.company={company}"), allow_empty=True)
    if dt == "Asset Repair":
        return _exists("Asset", "owned", f"owned.name={f('asset')} AND owned.company={company}")
    if dt in ADDITIONAL_SCOPES:
        return "1=1"
    if dt == "BOM":
        standard = f"{f('custom_tjy_standard_recipe')}=1"
        source = _exists(
            "BOM",
            "orig",
            f"orig.name={f('custom_tjy_meal_recipe_source')} "
            f"AND orig.company={company} AND orig.item={f('item')} AND orig.custom_tjy_standard_recipe=1",
        )
        from tongjianyun.food_reference_import import REFERENCE_FIELD
        from tongjianyun.standard_recipes import GUIDE_NOTE

        # Reference items are visible through this recipe draft only. They stay
        # outside normal food, purchase and inventory permission scopes.
        reference_draft = (
            f"{f('docstatus')}=0 AND {standard} AND COALESCE({f(GUIDE_NOTE)},'')<>''"
            if frappe.db.has_column("BOM", GUIDE_NOTE) and frappe.db.has_column("Item", REFERENCE_FIELD)
            else None
        )

        def recipe_ingredient(item):
            if not reference_draft:
                return _meal_item(item)
            reference = _exists(
                "Item", "guide_food",
                f"guide_food.name={item} AND LEFT(guide_food.{REFERENCE_FIELD}, 10) = 'tjy-guide:'",
            )
            return f"({_meal_item(item)} OR ({reference_draft} AND {reference}))"

        ingredients = row.every_row("items", "BOM Item", ("item_code",), recipe_ingredient)
        return f"({_meal_item(f('item'), dish_only=True)} AND ({standard} OR {source}) AND {ingredients})"
    if dt == "Production Plan":
        dishes = row.every_row(
            "po_items",
            "Production Plan Item",
            ("item_code",),
            lambda item: _meal_item(item, dish_only=True),
            allow_empty=True,
        )
        ingredients = row.every_row(
            "mr_items",
            "Material Request Plan Item",
            ("item_code",),
            _meal_item,
            allow_empty=True,
        )
        return (
            f"{f('custom_is_meal_plan')}=1 AND {f('custom_meal_batch')}={f('custom_meal_week')} "
            f"AND {_week(f('custom_meal_week'), company)} AND {dishes} AND {ingredients}"
        )
    if dt == "Material Request":
        return (
            f"{f('material_request_type')}='Purchase' AND {_request_rows(row, company)}"
        )
    if dt == "Purchase Order":
        # ERPNext first checks an empty target, before it maps the request rows.
        # The insert, which runs outside this scope, still checks every mapped row.
        source = _ORDER_TARGET.get()
        if (source and row.doc is source[0] and row.doc.is_new() and not row.doc.items
                and row.doc.company == source[2] and row.doc.custom_meal_week == source[3]):
            return f"({_week(f('custom_meal_week'), company)} AND {_request(_literal(source[1]), company)})"
        return (
            f"{_week(f('custom_meal_week'), company)} AND {_order_rows(row, company)}"
        )
    if dt == "Request for Quotation":
        return _rfq_rows(row, company)
    if dt == "Supplier Quotation":
        return row.every_row(
            "items",
            "Supplier Quotation Item",
            ("request_for_quotation", "item_code"),
            lambda key, item: (
                f"({_rfq(key, company, f('supplier'))} AND "
                f"{_matching_item('Request for Quotation Item', 'quoted', key, item)})"
            ),
        )
    if dt == "Purchase Receipt":
        source = _RECEIPT_TARGET.get()
        if (source and row.doc is source[0] and row.doc.is_new() and not row.doc.items
                and row.doc.company == source[2] and row.doc.supplier == source[3]):
            return _order(_literal(source[1]), company, f("supplier"))
        return row.every_row(
            "items",
            "Purchase Receipt Item",
            ("purchase_order", "item_code", "purchase_order_item"),
            lambda key, item, detail: (
                f"({_order(key, company, f('supplier'))} AND "
                f"{_matching_item('Purchase Order Item', 'ordered', key, item, detail)})"
            ),
        )
    if dt == "Purchase Invoice":
        source = _INVOICE_TARGET.get()
        if (source and row.doc is source[0] and row.doc.is_new() and not row.doc.items
                and row.doc.company == source[2] and row.doc.supplier == source[3]):
            return _receiving(_literal(source[1]), company, f("supplier"))
        return _invoice_rows(row, company, f("supplier"))
    if dt == "Payment Entry":
        refs = row.every_row(
            "references",
            "Payment Entry Reference",
            ("reference_doctype", "reference_name"),
            lambda kind, key: (
                f"({kind}='Purchase Invoice' AND {_invoice(key, company, f('party'))})"
            ),
        )
        return f"{f('payment_type')}='Pay' AND {f('party_type')}='Supplier' AND {refs}"
    if dt in _SOURCE_TYPES:
        link = "management_project" if dt == "Project" else "journal_entry"
        if (
            row.doc is not None
            and row.doc.is_new()
            and _SOURCE.get() == (dt, row.doc.get("company"))
        ):
            return "1=1"
        return _exists(
            _SOURCE_TYPES[dt],
            "src",
            f"src.{link}={f('name')} AND src.company={company}",
        )
    if dt == "Task":
        return _exists(
            "Tongjianyun Meal Weekly Task",
            "task",
            f"task.management_task={f('name')} AND task.company={company}",
        )
    if dt == "Stock Entry":
        action = f("custom_meal_action")

        def valid(item, source, target):
            route = (
                f"(({action}='领用' AND {source}=kday.source_warehouse AND {target}=kday.kitchen_warehouse) "
                f"OR ({action}='退料' AND {source}=kday.kitchen_warehouse AND {target}=kday.source_warehouse) "
                f"OR ({action} IN ('损耗','耗用') AND {source}=kday.kitchen_warehouse AND COALESCE({target},'')=''))"
            )
            return f"({_meal_item(item)} AND {route})"

        ingredients = row.every_row(
            "items",
            "Stock Entry Detail",
            ("item_code", "s_warehouse", "t_warehouse"),
            valid,
        )
        return _exists(
            "Meal Kitchen Day",
            "kday",
            f"kday.name={f('custom_meal_kitchen_day')} AND kday.company={company} "
            f"AND kday.meal_week={f('custom_meal_week')} AND {ingredients}",
        )
    if dt == "Bin":
        return f"{_meal_item(f('item_code'))} AND {_warehouse(f('warehouse'), company)}"
    if dt == "Stock Ledger Entry":
        rec = _exists(
            "Tongjianyun Canteen Receiving",
            "rec",
            f"rec.purchase_receipt={f('voucher_no')} AND rec.company={company}",
        )
        stock = _exists(
            "Stock Entry",
            "entry",
            f"entry.name={f('voucher_no')} AND entry.company={company} "
            f"AND {_business_proof('Stock Entry', Record('Stock Entry', 'entry'), 'entry.company')}",
        )
        return (
            f"{_meal_item(f('item_code'))} AND {_warehouse(f('warehouse'), company)} AND "
            f"(({f('voucher_type')}='Purchase Receipt' AND {rec}) OR ({f('voucher_type')}='Stock Entry' AND {stock}))"
        )
    raise ValueError(f"No business source policy for {dt}")


def _condition(rule, user=None, **kwargs):
    if not is_school_user(user):
        return ""
    companies = allowed_companies(user)
    return _local(rule, Record(rule, f"`tab{rule}`"), companies) if companies else "1=0"


def has_permission(doc, user=None, ptype=None, **kwargs):
    if not is_school_user(user):
        return True
    companies = allowed_companies(user)
    if not companies:
        return False
    doctype = doc.doctype
    target = _MOBILE_TARGET.get()
    if (target and target[0] is doc and doc.is_new() and ptype == "create"
            and target[1] == (user or frappe.session.user) and target[2] == doc.company
            and doc.company in companies and doctype in ("Stock Entry", "Purchase Receipt")):
        return True
    if doctype == "Item" and fee_item_write_allowed(doc, ptype):
        return True
    writable = ptype in ("write", "create", "submit", "cancel", "amend", "delete")
    if doctype == "Supplier" and writable:
        old_users = (
            set()
            if doc.is_new()
            else {
                user[0]
                for user in frappe.db.sql(
                    f"SELECT user FROM `tabPortal User` WHERE parenttype='Supplier' AND parentfield='portal_users' AND parent={_literal(doc.name)}"
                )
            }
        )
        if old_users != {row.get("user") for row in doc.get("portal_users") or []}:
            return False
    alias = "stored"
    if not doc.is_new():
        # A caller cannot turn an unrelated existing ERP document into a meal record to gain access.
        where = _local(doctype, Record(doctype, alias), companies, writable=writable)
        if not frappe.db.sql(
            f"SELECT 1 FROM `tab{doctype}` {alias} WHERE {alias}.name={_literal(doc.name)} AND {where}"
        ):
            return False
    if ptype in ("read", "select", "print", "email", "report") and not doc.is_new():
        return True
    where = _local(doctype, Record(doctype, None, doc), companies, writable=writable)
    return bool(frappe.db.sql(f"SELECT 1 WHERE {where}"))


PERMISSION_QUERIES = {}
HAS_PERMISSION = {}
for _doctype in (*NATIVE_GRANTS, *ADDITIONAL_SCOPES):
    _name = "query_" + _doctype.lower().replace(" ", "_")
    globals()[_name] = partial(_condition, _doctype)
    PERMISSION_QUERIES[_doctype] = f"tongjianyun.business_admin_scope.{_name}"
    HAS_PERMISSION[_doctype] = "tongjianyun.business_admin_scope.has_permission"
