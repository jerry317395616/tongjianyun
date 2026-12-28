"""Role-aware mobile review inbox. All mutations go through their originating workflow."""

import json
from datetime import date

import frappe
from . import bridge
from frappe.utils import getdate, strip_html

from tongjianyun import meal_purchasing
from tongjianyun.canteen_ops import common as c, menu_handoff as handoff, purchasing
from tongjianyun.canteen_ops import (
    quotation_review as quote,
    request_board as request,
    ui,
)
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_school import registers
from tongjianyun.tongjianyun_supervision import directory
from . import access as a, api, field, journal as j

CATEGORIES = {
    "menu": "周食谱",
    "request": "采购申请",
    "quote": "供应商报价",
    "order": "采购订单",
    "issue": "出库申请",
    "loss": "损耗申请",
    "fix": "整改复核",
    "statement": "供应商对账",
    "voucher": "财务申请",
}
QUOTE = "Supplier Quotation"
ENTRY = a.school.ENTRY
TYPES = {
    "menu": c.WEEK,
    "request": a.MR,
    "quote": QUOTE,
    "order": a.PO,
    "issue": ENTRY,
    "loss": ENTRY,
    "fix": c.FINDING,
    "statement": c.STATEMENT,
    "voucher": c.VOUCHER,
}
RETURN = "退回"
STALE = "待办已变化或当前账号不能办理，请刷新后核对。"


def accessible(ctx, dt):
    return "DocType:" + dt not in ctx.denied and frappe.has_permission(dt, "read")


def categories(ctx):
    if ctx.regional or "reviews" not in ctx.features:
        return []
    buyer = meal_purchasing._can_review(ctx.co)
    kinds = []
    if accessible(ctx, c.WEEK) and frappe.has_permission(c.WEEK, "submit"):
        kinds.append("menu")
    if (
        "request" in ctx.actions
        and accessible(ctx, a.MR)
        and frappe.has_permission(a.MR, "submit")
    ):
        kinds.append("request")
    if buyer and "supply" in ctx.features:
        if (
            accessible(ctx, QUOTE)
            and accessible(ctx, "Request for Quotation")
            and "Page:meal-quote-review" not in ctx.denied
            and frappe.has_permission(QUOTE, "submit")
        ):
            kinds.append("quote")
        if "orders" in ctx.actions and accessible(ctx, a.PO):
            kinds.append("order")
    if ctx.manager:
        kinds.extend(k for k in ("issue", "loss") if k in ctx.actions)
    if "fix" in ctx.actions and (ctx.manager or a.r.SAFETY in ctx.roles):
        kinds.append("fix")
    if "funds" in ctx.features:
        kinds.extend(
            k
            for k in ("statement", "voucher")
            if accessible(ctx, TYPES[k]) and frappe.has_permission(TYPES[k], "submit")
        )
    return kinds


def _queue_item(k, key, title, day, info="", tag="", version=""):
    return dict(
        kind="reviews",
        category=k,
        group=CATEGORIES[k],
        key=key,
        title=title or key,
        day=str(day or "")[:10],
        info=info,
        state=tag or "待审核",
        version=str(version or ""),
    )


def _list(dt, filters, fields):
    return frappe.get_list(
        dt,
        filters=filters,
        fields=fields.split(),
        order_by="modified desc",
        limit_page_length=0,
    )


def _order_actions(ctx, doc, step):
    if (
        doc.owner == ctx.actor
        or doc.docstatus
        or not doc.custom_meal_week
        or step.get("blocked")
    ):
        return {}
    confirmed = (
        frappe.parse_json(doc.custom_meal_quote_snapshot or "{}").get("confirmed")
        is True
    )
    can_confirm = (
        not confirmed
        and doc.has_permission("write")
        and doc.items
        and all(i.supplier_quotation for i in doc.items)
    )
    if can_confirm:
        return (
            {"combined": "确认报价并复核价格"}
            if step.get("combined") and accessible(ctx, c.PRICE)
            else {"confirm": "确认报价"}
        )
    if not confirmed:
        return {}
    if step.get("reason"):
        draft = step.get("draft")
        if (
            draft
            and step.get("can_submit")
            and accessible(ctx, c.PRICE)
            and frappe.db.get_value(c.PRICE, draft, "owner") != ctx.actor
        ):
            return {"price": "通过价格复核"}
        return {}
    if doc.has_permission("submit"):
        return {"submit": "提交采购订单"}
    return {}


def _finance_allowed(ctx, doc):
    if doc.owner == ctx.actor or doc.docstatus or not doc.has_permission("submit"):
        return False
    day = doc.to_date if doc.doctype == c.STATEMENT else doc.posting_date
    policy = c.active_policy(ctx.id, getdate(day), required=False) if day else None
    return bool(
        policy and (not policy.finance_reviewer or policy.finance_reviewer == ctx.actor)
    )


def _pending(ctx, k):
    dt = TYPES[k]
    if k in ("issue", "loss"):
        q = frappe._dict(start=date.min.replace(year=1900), end=ctx.today)
        for r in registers.records(ctx, k, q):
            if (
                r["state"] == "待审核"
                and not r["self_review"]
                and r["values"].get("库房") in (ctx.loss_stores if k == "loss" else ctx.stores)
            ):
                v = r["values"]
                yield _queue_item(
                    k,
                    r["key"],
                    v["食材"],
                    r["day"],
                    f"{v.get('损耗量' if k == 'loss' else '申请量', '')} {v.get('单位', '')} · {v['库房']}",
                    version=r["version"],
                )
        return
    if k == "fix":
        for row in api.records(ctx, "fix"):
            if "通过" in row["actions"]:
                yield _queue_item(
                    k,
                    row["id"],
                    row["title"],
                    row["fields"]["期限"],
                    row["fields"]["问题"],
                    "待复核",
                    row["version"],
                )
        return
    if k == "request":
        rows = frappe.get_list(
            dt,
            filters=dict(company=ctx.co, material_request_type="Purchase", docstatus=0),
            fields=request.FIELDS,
            limit_page_length=0,
        )
        for r in request.project(rows):
            if r.canteen != ctx.id or r.owner == ctx.actor or r.stage != "待审核":
                continue
            if r.reviewable or (
                r.source == "现场申购"
                and bridge.review_job(frappe.get_doc(dt, r.name), ctx.id)
            ):
                yield _queue_item(
                    k,
                    r.name,
                    r.get("title") or r.source,
                    r.schedule_date or r.transaction_date,
                    f"{r.applicant} · {r.food_count} 种食材 · {r.total} 行",
                    version=r.modified,
                )
        return
    if k == "quote":
        for row in quote.queue():
            if row.company != ctx.co or row.state != "待审核":
                continue
            q, _, site = quote._pair(row.name)
            if (
                site.name == ctx.id
                and q.owner != ctx.actor
                and q.has_permission("submit")
            ):
                yield _queue_item(
                    k,
                    row.name,
                    row.supplier_name or row.supplier,
                    row.valid_till,
                    f"{row.lines} 行 · {row.flagged} 行需关注 · {row.currency} {row.net_total}",
                    version=row.modified,
                )
        return
    filters = dict(company=ctx.co, docstatus=0, owner=["!=", ctx.actor])
    if k == "menu":
        filters.update(custom_tjy_canteen=ctx.id)
    elif k == "order":
        filters.update(custom_meal_week=["is", "set"])
    else:
        filters.update(canteen=ctx.id)
    for row in _list(dt, filters, "name modified"):
        doc = frappe.get_doc(dt, row.name)
        if not doc.has_permission("read"):
            continue
        if k == "menu":
            state = handoff.context(doc)
            if state and state["can_review"] and not state["reviewed"]:
                yield _queue_item(
                    k,
                    doc.name,
                    doc.title,
                    doc.week_start,
                    "食谱审核 · 通过后继续采购核对",
                    version=row.modified,
                )
            elif not state and doc.stock_reviewed and doc.has_permission("submit"):
                yield _queue_item(
                    k,
                    doc.name,
                    doc.title,
                    doc.week_start,
                    "库存已核对 · 待提交周食谱",
                    version=row.modified,
                )
        elif k == "order":
            if purchasing.order_site(doc, strict=False) != ctx.id:
                continue
            step = ui.order_review_status(doc.name)
            choices = _order_actions(ctx, doc, step)
            if choices:
                yield _queue_item(
                    k,
                    doc.name,
                    doc.supplier_name or doc.supplier,
                    doc.schedule_date,
                    f"{doc.currency} {doc.grand_total} · {len(doc.items)} 行",
                    next(iter(choices.values())),
                    row.modified,
                )
        elif _finance_allowed(ctx, doc):
            if k == "statement":
                if doc.supplier_confirmed_at or (
                    doc.supplier_statement_no and doc.supplier_response
                ):
                    yield _queue_item(
                        k,
                        doc.name,
                        doc.supplier,
                        doc.to_date,
                        f"核对净额 {doc.net_total}",
                        version=row.modified,
                    )
            elif doc.evidence:
                yield _queue_item(
                    k,
                    doc.name,
                    doc.operation,
                    doc.posting_date,
                    f"{doc.external_reference} · {doc.amount}",
                    version=row.modified,
                )


def inbox(ctx):
    items, skipped = [], []
    for k in categories(ctx):
        try:
            items.extend(_pending(ctx, k))
        except (
            frappe.PermissionError,
            frappe.DoesNotExistError,
            frappe.ValidationError,
        ):
            frappe.clear_last_message()
            skipped.append(CATEGORIES[k])
    return dict(
        rows=sorted(items, key=lambda r: r["day"] or "9999"), incomplete=skipped
    )


def _pack(k, doc, fields, rows, actions, notes=None, **extra):
    return dict(
        category=k,
        group=CATEGORIES[k],
        key=doc.name,
        version=str(doc.modified),
        fields=fields,
        rows=rows,
        choices=actions,
        notes=[str(v) for v in (notes or []) if v],
        **extra,
    )


def _doc(ctx, k, key, lock):
    dt = TYPES[k]
    filters = dict(company=ctx.co, name=key, docstatus=0)
    if k == "menu":
        filters["custom_tjy_canteen"] = ctx.id
    elif k in ("statement", "voucher"):
        filters["canteen"] = ctx.id
    c.permission(frappe.db.exists(dt, filters), STALE)
    d = c.linked(dt, key, lock=lock)
    c.permission(
        d.owner != ctx.actor and d.company == ctx.co and not d.docstatus, STALE
    )
    return d


def _rows_menu(doc):
    from tongjianyun.meal_adjustments import get_effective_meals

    return [
        dict(
            title=f"{meal.meal_date} · {meal.meal_type}",
            detail="停供" if meal.get("service_suspended") else meal.menu or "待编排",
            info=f"{meal.planned_headcount or 0} 人",
        )
        for meal in get_effective_meals(doc)
    ]


def _menu(ctx, doc):
    state = handoff.context(doc)
    fields = {
        "食谱": doc.title,
        "起始日期": doc.week_start,
        "库存": "已核对" if doc.stock_reviewed else "待核对",
    }
    notes = []
    rows = _rows_menu(doc)
    if state:
        c.permission(state["can_review"] and not state["reviewed"], STALE)
        checks = handoff.review_checks(doc.name, str(doc.modified))
        actions = {"return": RETURN}
        if checks.get("blocker"):
            notes.append(strip_html(checks["blocker"]))
        else:
            fields.update(
                {
                    "过敏提示": checks["cautions"],
                    "周营养达标率": f"{checks['rate']}%"
                    if checks["rate"] is not None
                    else "未核算",
                }
            )
            if checks["estimated"]:
                notes.append("部分营养值使用相近食材估算。")
            notes.extend(
                f"{r['date'] or r['scope']} · {r['label']} {r['value']}{r['unit']} · {r['status']}"
                for r in checks["deviations"]
            )
            actions["review"] = "审核通过"
        notes.insert(0, "本次只审核本版食谱，采购核对和公示分开办理。")
    else:
        c.permission(doc.stock_reviewed and doc.has_permission("submit"), STALE)
        actions = {"submit": "审核并提交周食谱"}
        notes.append("此周食谱使用直接提交流程。提交后原单将生效，请确认餐次及用量。")
    return _pack("menu", doc, fields, rows, actions, notes)


def _order(ctx, doc):
    c.permission(purchasing.order_site(doc, strict=False) == ctx.id, STALE)
    step = ui.order_review_status(doc.name)
    choices = _order_actions(ctx, doc, step)
    c.permission(choices, STALE)
    fields = {
        "供应商": doc.supplier_name or doc.supplier,
        "金额": f"{doc.currency} {doc.grand_total}",
        "食谱": doc.custom_meal_week,
        "预计到货": doc.schedule_date,
        "价格复核": step.get("reason") or "无需补充复核",
    }
    notes = [step.get("regional_warning")]
    more = {}
    if "combined" in choices or "price" in choices:
        price = a.checked(ctx, c.PRICE, step["draft"])
        price.check_permission("read")
        c.permission(price.owner != ctx.actor and price.purchase_order == doc.name)
        more = {"price": price.name, "price_version": str(price.modified)}
        fields.update(
            {"价格复核单": price.name, "选价依据": price.decision_reason or "待补充"}
        )
        for row in (frappe.parse_json(price.basis) or {}).get("rows", []):
            if row.get("reasons"):
                notes.append(
                    f"{row.get('item_code') or row.get('item') or '例外价格'} · {'、'.join(row['reasons'])}"
                )
    rows = [
        dict(
            title=r.item_name or r.item_code,
            detail=f"{r.qty:g} {r.uom} × {r.rate:g} · {r.amount:g}",
            info=str(r.schedule_date or ""),
        )
        for r in doc.items
    ]
    return _pack("order", doc, fields, rows, choices, notes, **more)


def _request(ctx, doc):
    r = request.detail(doc.name)
    c.permission(r.canteen == ctx.id and (r.reviewable or r.can_review_mobile), STALE)
    fields = {
        "申请人": r.applicant,
        "来源": r.source,
        "需用日期": r.schedule_date,
        "预计金额": r.estimate if r.estimate else "待核价",
    }
    choices = {"return": RETURN} if r.reviewable else {}
    notes = [r.source_note, r.dispatch_error, *r.issues]
    if r.can_review_mobile:
        choices["onsite"] = "复核现场申购"
    elif r.dispatch_to and not r.dispatch_error:
        choices["approve"] = "通过并下发采购"
        fields["下发给"] = r.dispatch_label
    rows = [
        dict(
            title=i["title"],
            detail=f"{i['qty']:g} {i['unit']}",
            info=f"估算 {i['amount']:g}" if i["amount"] else "",
        )
        for i in r.lines
    ]
    return _pack(
        "request", doc, fields, rows, choices, notes, dispatch=r.dispatch_to or ""
    )


def _quote(ctx, doc):
    d = quote.detail(doc.name)
    c.permission(d["canteen"] == ctx.id and d["can_review"], STALE)
    rows = [
        dict(
            id=i["id"],
            title=i["title"],
            detail=f"{i['quantity']:g} {i['unit']} × {i['rate'] if i['rate'] is not None else '缺价'}",
            info=f"{i['day']} · 历史中位价 {i.get('reference') if i.get('reference') is not None else '暂无'}",
            warning="、".join(i["errors"] + i["alerts"]),
        )
        for i in d["rows"]
    ]
    choices = {"note": "记录意见"}
    if d["accepts"]:
        choices["return"] = "退回重报"
    if not d["problems"]:
        choices["approve"] = "审核通过"
    fields = {
        "供应商": d["supplier"],
        "询价单": d["inquiry"],
        "有效期至": d["valid_till"],
        "报价": f"{d['submitted_currency']} {d['submitted_total']}",
        "价格异常": d["alerts"],
        "可比报价": d["comparable"],
    }
    return _pack(
        "quote",
        doc,
        fields,
        rows,
        choices,
        [*d["problems"], d["terms"], d["note"]],
        basis=d["version"],
    )


def _financial(ctx, doc, k):
    c.permission(_finance_allowed(ctx, doc), STALE)
    if k == "statement":
        c.permission(
            doc.supplier_confirmed_at
            or (doc.supplier_statement_no and doc.supplier_response)
        )
        fields = {
            "供应商": doc.supplier,
            "账期": f"{doc.from_date} 至 {doc.to_date}",
            "结算净额": doc.net_total,
            "回执": doc.supplier_confirmed_at or doc.supplier_statement_no,
        }
        rows = [
            dict(
                title=r.item_code,
                detail=f"{r.purchase_receipt} · 数量 {r.quantity:g} · 单价 {r.get('unit_rate') or 0}",
                warning=r.reason if r.disputed else "",
            )
            for r in doc.items
        ]
    else:
        c.permission(doc.evidence, STALE)
        fields = {
            "类型": doc.operation,
            "单据日期": doc.posting_date,
            "依据": doc.external_reference,
            "金额": doc.amount,
            "借方": doc.debit_account,
            "贷方": doc.credit_account,
        }
        rows = []
    return _pack(
        k,
        doc,
        fields,
        rows,
        {"submit": "确认复核"},
        ["请核对原始凭证。复核不会代付或自动记账。"],
    )


def inspect(ctx, k, key, lock=False):
    c.permission(isinstance(k, str) and k in categories(ctx), STALE)
    key = text(key, 140, True)
    if k in ("issue", "loss"):
        doc = a.checked(ctx, ENTRY, key, lock)
        c.permission(
            doc.kind == k and doc.state == "待审核" and doc.day <= ctx.today, STALE
        )
        v = next(
            (
                r
                for r in api.entries(frappe._dict({**ctx, "day": getdate(doc.day)}), k)
                if r["id"] == key
            ),
            None,
        )
        c.permission(v and "审核通过" in v["actions"], STALE)
        return _pack(
            k,
            doc,
            {"日期": doc.day, **v["fields"]},
            [],
            {"return": RETURN, "approve": "审核通过"},
            photo=v["photo"],
        )
    if k == "fix":
        doc = a.checked(ctx, c.FINDING, key, lock)
        doc.check_permission("read")
        doc.check_permission("write")
        c.permission(doc.assigned_to != ctx.actor and doc.progress == "待复核", STALE)
        return _pack(
            k,
            doc,
            {
                "问题": doc.finding_title,
                "说明": doc.description,
                "整改": doc.rectification,
                "到期": doc.due_date,
            },
            [],
            {"return": RETURN, "approve": "通过复核"},
            photo=bool(doc.evidence),
        )
    doc = _doc(ctx, k, key, lock)
    if k in ("statement", "voucher"):
        return _financial(ctx, doc, k)
    return {"menu": _menu, "quote": _quote, "order": _order, "request": _request}[k](
        ctx, doc
    )


@frappe.whitelist(methods=["GET"])
def detail(company, canteen, category, key):
    ctx = a.context(company, canteen)
    card = inspect(ctx, category, key)
    return dict(card, stamp=a.digest(card))


def _commit(ctx, kind, d):
    k, key, op = d.get("category"), d.get("key"), d.get("op")
    card = inspect(ctx, k, key, True)
    c.require(
        a.digest(card) == d.get("stamp"), "单据、分工或核价依据发生变化，请重新核对。"
    )
    c.permission(isinstance(op, str) and op in card["choices"], STALE)
    note = text(
        d.get("note", ""),
        300 if k in ("issue", "loss") else 500,
        op in ("return", "note") or k == "fix",
    )
    version = card["version"]
    dt = TYPES[k]
    if k in ("issue", "loss"):
        registers.change(ctx.co, ctx.id, k, key, version, card["choices"][op], note)
    elif k == "fix":
        field.fix(
            ctx,
            k,
            dict(
                key=key,
                version=version,
                op="通过" if op == "approve" else RETURN,
                note=note,
            ),
        )
    elif k == "menu" and op != "submit":
        handoff.handoff(key, version, op, note)
    elif k == "quote":
        selected = d.get("items", [])
        c.require(
            isinstance(selected, list) and all(isinstance(v, str) for v in selected),
            "请核对退回明细。",
        )
        quote.decide(
            key, card["basis"], op, note, json.dumps(selected if op == "return" else [])
        )
    elif k == "request":
        if op == "onsite":
            bridge.review_mobile(key, version)
        else:
            request.review(key, op, note, version, card["dispatch"])
    elif k == "order" and op in ("combined", "confirm"):
        meal_purchasing.confirm_purchase_order_quote(
            key, version, card.get("price"), card.get("price_version")
        )
    elif k == "order" and op == "price":
        price = a.checked(ctx, c.PRICE, card["price"], True)
        c.permission(
            str(price.modified) == card["price_version"]
            and price.purchase_order == key
            and price.owner != ctx.actor
        )
        price.check_permission("submit")
        price.submit()
    elif op == "submit" and k in ("menu", "order", "statement", "voucher"):
        doc = c.linked(dt, key, "submit", lock=True)
        c.permission(doc.owner != ctx.actor and str(doc.modified) == version)
        doc.submit()
    else:
        frappe.throw(STALE)
    return dict(type=dt, id=key, state=card["choices"][op], category=k, note=note)


@frappe.whitelist(methods=["POST"])
def decide(data):
    d = directory._object(data)
    c.permission(d.get("user") == a.scoped_user(), "账号已切换，请重新打开工作台。")
    directory._locked()
    ctx = a.context(d.get("company"), d.get("canteen"))
    a.require_feature(ctx, "reviews")
    result = j.run(ctx, "reviews", d, _commit)
    frappe.publish_realtime(
        "tjy_mobile_changed", {"day": str(ctx.day)}, user=ctx.actor, after_commit=True
    )
    return result
