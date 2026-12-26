"""Mobile jobs exposed to the existing meal, school and stock screens."""

import json
import re

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c


def mobile_request_tasks(q, site):
    """Include standalone on-site requests even if there is no published menu."""
    from tongjianyun.canteen_ops import request_board as board
    from tongjianyun.canteen_ops.home_tasks import visible
    from tongjianyun.tongjianyun_mobile import access as mobile
    from tongjianyun.tongjianyun_mobile.stock import verified_request_sites

    rows = visible(
        board.MR,
        dict(
            company=site.company,
            material_request_type="Purchase",
            docstatus=0,
            custom_meal_superseded_by=("is", "not set"),
        ),
    )
    if not rows or not frappe.db.table_exists(mobile.DT):
        return
    refs = frappe.get_all(
        mobile.DT,
        filters=dict(
            company=site.company,
            canteen=site.name,
            kind="request",
            record_type=board.MR,
            reference=["in", [r.name for r in rows]],
        ),
        pluck="reference",
    )
    drafts = {name: frappe.get_doc(board.MR, name) for name in set(refs)}
    for name, location in verified_request_sites(drafts).items():
        doc = drafts[name]
        if location != site.name or not doc.has_permission("read"):
            continue
        own = doc.owner == q.user
        if not own and not review_job(doc, location):
            continue
        q.add(
            (board.MR, name),
            "现场申购待复核" if own else "复核现场申购",
            dict(
                kind="list",
                doctype=board.MR,
                open_request=name,
                label="查看申请" if own else "复核申购",
            ),
            group="buying",
            waiting=own,
            waiting_for="等其他审核员复核",
            date=doc.schedule_date,
            priority=10,
            detail=f"{name} · {len(doc.items)} 行食材 · 独立于周食谱采购",
        )


def review_job(doc, canteen):
    from tongjianyun.tongjianyun_mobile import access as mobile

    if (
        doc.docstatus
        or doc.owner == frappe.session.user
        or not frappe.has_permission(mobile.MR, "submit", doc=doc)
    ):
        return None
    if canteen not in mobile.schools().get(doc.company, {}):
        return None
    ctx = mobile.context(doc.company, canteen)
    if "request" not in ctx.actions:
        return None
    return frappe.db.get_value(
        mobile.DT,
        dict(
            company=doc.company,
            canteen=canteen,
            actor=doc.owner,
            record_type=mobile.MR,
            reference=doc.name,
            kind="request",
        ),
        "name",
        order_by="creation asc, name asc",
    )


def approval(company, canteen, name, owner):
    from . import access as mobile

    return frappe.db.get_value(
        mobile.DT,
        dict(
            company=company,
            canteen=canteen,
            record_type=mobile.MR,
            reference=name,
            kind="request",
            actor=["!=", owner],
        ),
        ["actor", "creation"],
        as_dict=True,
        order_by="creation asc",
    )


def review_mobile(name, modified):
    """Use the same versioned approval and audit trail as the mobile workbench."""
    from tongjianyun.tongjianyun_mobile import access as mobile, api

    from tongjianyun.canteen_ops.request_board import (
        FIELDS,
        MR,
        linked,
        permission,
        project,
        require,
    )

    doc = linked(MR, name)
    require(
        doc.material_request_type == "Purchase" and str(doc.modified) == modified,
        "申请已变化，请刷新后核对。",
    )
    row = next(project([frappe._dict({k: doc.get(k) for k in FIELDS})]), None)
    permission(row and row.source == "现场申购")
    job = review_job(doc, row.canteen)
    permission(job, "请由有移动申购复核权限的其他人员办理。")
    result = api.submit(
        dict(
            company=doc.company,
            canteen=row.canteen,
            day=str(getdate()),
            kind="request",
            op="复核提交",
            job=job,
            user=mobile.scoped_user(),
            version=modified,
            uid=mobile.digest("desk-review", name, modified),
        )
    )
    return dict(name=result["id"], state=result["state"])


def count_history(ctx, site, native):
    """Physical counts are immutable evidence. An adjustment is a separate, optional document."""
    from tongjianyun.canteen_ops.reports import STOCK_COUNT, date_filter, decimal
    from . import access as mobile

    if site.name not in mobile.schools().get(site.company, {}):
        return []
    scope = mobile.context(site.company, site.name)
    if "count" not in scope.actions:
        return []
    stores = scope.stores
    counts = frappe.get_all(
        mobile.DT,
        filters=dict(
            scope.filters, kind="count", record_type="实盘", work_date=date_filter(ctx)
        ),
        fields=["name", "work_date", "payload"],
        order_by="work_date desc, creation desc",
    )
    if not counts:
        return []
    adjusted = {
        log.reference: json.loads(log.payload).get("doc")
        for log in frappe.get_all(
            mobile.DT,
            filters=dict(
                scope.filters,
                kind="adjusted",
                reference=["in", [c.name for c in counts]],
            ),
            fields=["reference", "payload"],
        )
    }
    rows = []
    for event in counts:
        data = json.loads(event.payload)["result"]
        warehouse = data["store"]
        if warehouse not in stores or (
            ctx.filters.warehouse and ctx.filters.warehouse != warehouse
        ):
            continue
        key = adjusted.get(event.name)
        adjustment = native.get(key)
        if ctx.filters.stock_reconciliation and not adjustment:
            continue
        for item in data["lines"]:
            before, after = decimal(item["book"]), decimal(item["qty"])
            delta = after - before
            row = dict(
                ctx.scope(site),
                date=event.work_date,
                item_code=item["code"],
                warehouse=warehouse,
                expected=float(before),
                actual=float(after),
                difference=float(delta),
                count_id=event.name,
                stage="账实相符" if not delta else "实盘有差异",
            )
            if adjustment and delta:
                row.update(
                    source_type=STOCK_COUNT,
                    source=key,
                    stage="已过账" if adjustment.docstatus else "调整草稿",
                )
            rows.append(row)
    return rows


def legacy_issues(ctx, requests):
    """Quarantine matching old mobile receipts. A note is never proof of a link."""
    if not requests:
        return {}
    keys = {key.casefold(): key for key in requests}
    found = {}
    # Only original, unlinked mobile corrections in this school and canteen.
    rows = frappe.db.sql(
        """
        SELECT DISTINCT s.name, s.remarks, s.docstatus, s.posting_date, d.s_warehouse,
               d.item_code, d.uom, d.qty, d.conversion_factor
        FROM `tabTongjianyun Mobile Operation` m
        JOIN `tabStock Entry` s ON s.name=m.reference AND s.company=m.company
        JOIN `tabStock Entry Detail` d ON d.parent=s.name AND d.parenttype='Stock Entry'
        WHERE m.company=%s AND m.canteen=%s AND m.kind='out' AND m.record_type='Stock Entry'
          AND s.docstatus<2 AND s.purpose='Material Issue' AND s.remarks LIKE %s
          AND d.item_code IN %s AND s.posting_date >= %s
    """,
        (
            ctx.co,
            ctx.id,
            "补录出库 · %",
            tuple({v["食材"] for day, v in requests.values()}),
            min(day for day, v in requests.values()),
        ),
        as_dict=True,
    )
    for row in rows:
        for word in re.findall(r"[a-zA-Z0-9_-]+", row.remarks or ""):
            key = keys.get(word.casefold())
            if not key:
                continue
            day, v = requests[key]
            if (
                getdate(row.posting_date) >= getdate(day)
                and row.s_warehouse == v["库房"]
                and row.item_code == v["食材"]
                and row.uom == v["单位"]
                and row.conversion_factor == 1
                and c.decimal(row.qty) == c.decimal(v["申请量"])
            ):
                found.setdefault(key, set()).add(row.name)
    return found


def reconcile_issue(company, canteen, key, version, entry):
    """An operator confirms an existing posting. Never create or post stock here."""
    from tongjianyun.tongjianyun_cockpit.access import text
    from tongjianyun.tongjianyun_school.registers import (
        ENTRY,
        bind_issue,
        context,
        directory,
        get_record,
        stock_allowed,
    )

    directory._locked()
    ctx = context(company, canteen)
    c.permission(stock_allowed(ctx))
    doc = get_record(ctx, key, "issue", True)
    data = json.loads(doc.payload)
    c.require(
        doc.state == "已审核"
        and str(doc.modified) == version
        and not data.get("entry"),
        "申请已更新，请刷新核对",
    )
    v = data["values"]
    frappe.get_doc("Warehouse", v["库房"]).check_permission("read")
    entry = text(entry, 140, True)
    c.require(
        legacy_issues(ctx, {doc.name: (doc.day, v)}).get(doc.name) == {entry},
        "未找到唯一匹配的补录出库单，请先核对历史凭证",
    )
    stock = frappe.get_doc("Stock Entry", entry, for_update=True)
    stock.check_permission("read")
    c.require(
        stock.company == ctx.co and stock.docstatus == 1 and len(stock.items) == 1,
        "仅支持核对已提交的单行补录出库单",
    )
    from tongjianyun.tongjianyun_mobile.stock import seal

    original = frappe.db.get_value(
        "Tongjianyun Mobile Operation",
        dict(ctx.filters, kind="out", reference=entry, record_type="Stock Entry"),
        "payload",
        order_by="creation asc",
    )
    result = json.loads(original)["result"]
    c.require(
        not result.get("issues") and result.get("seal") == seal(stock),
        "补录凭证已变更或关联，请核对",
    )
    for raw in frappe.get_all(
        ENTRY,
        filters=dict(company=ctx.co, kind="issue", state="已审核"),
        pluck="payload",
    ):
        c.require(json.loads(raw).get("entry") != entry, "该补录单已关联其他申请")
    bind_issue(ctx, doc, entry, "人工核对并关联历史出库")
    return entry
