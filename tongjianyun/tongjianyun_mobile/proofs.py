"""Document proofs shared with native ERP permission hooks. Keep imports acyclic."""

from contextlib import contextmanager
from contextvars import ContextVar
import frappe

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


def proof(row, company, kinds):
    """A stored mobile job is required. Warehouse membership alone never grants access."""
    from tongjianyun.business_admin_scope import _literal, _meal_item

    if not frappe.db.table_exists("Tongjianyun Mobile Operation"):
        return "0=1"
    dt = row.doctype
    if dt == "Material Request":
        child, stores = "Material Request Item", ("warehouse",)
    else:
        child, stores = "Stock Entry Detail", ("s_warehouse", "t_warehouse")

    def valid(item, *warehouses):
        location = (
            "COALESCE(" + ",".join(f"NULLIF({w},'')" for w in warehouses) + ",'')"
        )
        rule = f"{location} IN (kitchen.raw_warehouse,kitchen.kitchen_warehouse)"
        if dt == "Stock Entry":
            src, dst = warehouses
            normal = rule + (
                f" AND ((mobile.kind='in' AND COALESCE({src},'')='' AND {row.field('purpose')}='Material Receipt')"
                f" OR (mobile.kind='out' AND COALESCE({dst},'')='' AND {row.field('purpose')}='Material Issue'))"
            )
            isolated = (
                f"(mobile.kind='isolate' AND {src}=kitchen.raw_warehouse "
                f"AND {dst}=kitchen.quarantine_warehouse AND {row.field('purpose')}='Material Transfer')"
                f" OR (mobile.kind='isolated_loss' AND {src}=kitchen.quarantine_warehouse "
                f"AND COALESCE({dst},'')='' AND {row.field('purpose')}='Material Issue')"
            )
            rule = f"(({normal}) OR {isolated})"
        return f"({rule} AND {_meal_item(item)})"

    lines = row.every_row("items", child, ("item_code", *stores), valid)
    return (
        "EXISTS (SELECT 1 FROM `tabTongjianyun Mobile Operation` mobile "
        "JOIN `tabTongjianyun Canteen` kitchen ON kitchen.name=mobile.canteen AND kitchen.company=mobile.company "
        f"WHERE mobile.company={company} AND mobile.record_type={_literal(dt)} "
        f"AND mobile.reference={row.field('name')} AND mobile.kind IN ({kinds}) AND {lines})"
    )


def creating(doc, user, ptype, companies):
    target = _MOBILE_TARGET.get()
    return bool(
        target
        and target[0] is doc
        and doc.is_new()
        and ptype == "create"
        and target[1] == (user or frappe.session.user)
        and target[2] == doc.company
        and doc.company in companies
        and doc.doctype in ("Stock Entry", "Purchase Receipt")
    )
