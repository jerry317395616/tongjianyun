"""Read the same native stock-unit balances for term, task and sign-off."""
from collections import defaultdict

EPSILON = 1e-8


def outstanding(row):
    return float(row.stock_qty or 0) - max(float(row.ordered_qty or 0), float(row.received_qty or 0))


def progress(request, items):
    if request.docstatus != 1:
        return False, "待采购审核" if request.docstatus == 0 else "申请已取消"
    if request.status in ("Stopped", "Cancelled") or request.get("custom_meal_superseded_by"):
        return False, "申请已停止或替代，待核对"
    if not items or any(not row.stock_qty or float(row.stock_qty) <= 0 for row in items):
        return False, "采购明细待核对"
    remaining = sum(outstanding(row) > EPSILON for row in items)
    if not remaining:
        return True, "已全部下单"
    if any(max(float(row.ordered_qty or 0), float(row.received_qty or 0)) > EPSILON for row in items):
        return False, "部分下单"
    return False, "申请已审核，待下单"


def request_states(company, names, *, lock=False):
    """Only return non-identifying milestones. Never expose prices, documents or suppliers."""
    import frappe

    names = sorted(set(filter(None, names)))
    if not names:
        return {}
    scope = {"name": ["in", names], "company": company, "material_request_type": "Purchase"}
    fields = ["name", "docstatus", "status", "custom_meal_superseded_by"]
    if lock:
        from tongjianyun.canteen_ops.common import locked_rows
        fetch = locked_rows
    else:
        fetch = frappe.get_all
    parents = fetch("Material Request", filters=scope, fields=fields)
    approved = [row.name for row in parents if row.docstatus == 1]
    lines = defaultdict(list)
    if approved:
        for line in fetch("Material Request Item", filters={
            "parenttype": "Material Request", "parentfield": "items", "parent": ["in", approved],
        }, fields=["parent", "stock_qty", "ordered_qty", "received_qty"]):
            lines[line.parent].append(line)
    return {row.name: progress(row, lines[row.name]) for row in parents}
