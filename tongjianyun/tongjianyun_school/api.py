"""School-wide desk and guided procurement using existing native authorizations."""

import json
import frappe
from frappe.utils import getdate
from tongjianyun import business_roles as r, meal_procurement
from tongjianyun.canteen_ops import common as c, home, weekly_progress, request_progress
from tongjianyun.tongjianyun_cockpit.access import window, text
from tongjianyun.tongjianyun_supervision import menu_catalog, school_menus
from . import access as ac, organization, registers, reports


@frappe.whitelist(methods=["GET"])
def options():
    choices = ac.schools()
    c.permission(bool(choices), "当前账号没有已授权的学校，请联系管理员。")
    return dict(
        today=str(getdate()),
        default=frappe.defaults.get_user_default("Company"),
        schools=[
            dict(
                name=co,
                sites=[
                    dict(name=k, label=v.canteen_name or k) for k, v in sites.items()
                ],
            )
            for co, sites in choices.items()
        ],
    )


def areas(ctx):
    hidden = {v[-1] for k, v in menu_catalog.ENTRIES.items() if k in ctx.denied}
    if "Page:canteen-cockpit" in ctx.denied:
        hidden.update(ac.LINKS["monitor"].split())
    return [
        dict(
            key=k,
            title=ac.AREAS[k][0],
            links=[n for n in ac.LINKS[k].split() if n not in hidden],
        )
        for k in ctx.areas
    ]


def _supplier(ctx):
    from tongjianyun.tongjianyun_supplier.access import reviewers
    return ctx.id in reviewers().get(ctx.co, {})


def _mobile(ctx):
    from tongjianyun.tongjianyun_mobile.access import enabled
    return bool(ctx.id and enabled(ctx))


def _publishing(ctx):
    from tongjianyun.tongjianyun_family.access import staff_allowed
    return bool(ctx.id and staff_allowed(ctx))


def safety(ctx, day):
    if not ctx.id or not ac.can(ctx, [r.HEALTH, r.SAFETY, r.KITCHEN]):
        return []
    rules = {}
    for row in frappe.get_all(
        ac.ENTRY,
        filters=dict(ctx.filters, state="在用", kind="panels"),
        fields=["payload"],
    ):
        val = json.loads(row.payload)["values"]
        rules[val["关注指标"]] = val
    result = []
    for title, dt, field in [
        ("食品留样", c.SAMPLE, "meal_date"),
        ("陪餐记录", c.COMPANION, "meal_date"),
        ("食安检查", "Tongjianyun Meal Safety Check", "service_date"),
        ("监管整改", c.FINDING, "due_date"),
    ]:
        if "DocType:" + dt in ctx.denied or not frappe.has_permission(dt, "read"):
            continue
        filters = dict(ctx.filters)
        filters[field] = day
        if dt != c.FINDING:
            filters["docstatus"] = 1
        n = len(frappe.get_list(dt, filters=filters, pluck="name", limit_page_length=0))
        threshold = rules.get(title)
        warn = False
        hint = ""
        if threshold:
            cut = int(float(threshold["提醒值"]))
            warn = n < cut if threshold["触发条件"] == "低于" else n > cut
            hint = threshold["触发条件"] + str(cut) + " 条提醒"
        result.append(
            dict(
                label=title + ("到期" if dt == c.FINDING else ""),
                count=n,
                hint=hint,
                warn=warn,
            )
        )
    return result


def authorized(fn):
    try:
        return fn() or {}
    except frappe.PermissionError:
        frappe.clear_messages()
        return {}


def queue(model, key):
    result = []
    for row in model.get(key, []):
        action = row.get("action") or {}
        result.append(
            {
                **{
                    k: row.get(k)
                    for k in ("title", "detail", "date", "group", "alert", "status", "deadline", "waiting", "blocked", "waiting_for")
                },
                "action": {
                    k: action.get(k) for k in ("kind", "doctype", "name", "label", "view", "operation", "entry", "slot")
                },
            }
        )
    return result


def buyer(ctx):
    return bool(
        ctx.id
        and ac.can(
            ctx,
            [r.BUYER, r.STOCK],
            "DocType:" + c.WEEK,
            "DocType:Material Request",
            "DocType:Purchase Order",
            "DocType:Supplier Quotation",
        )
        and frappe.has_permission(c.WEEK, "read")
        and frappe.has_permission("Material Request", "read")
    )


@frappe.whitelist(methods=["GET"])
def dashboard(company, canteen="", day=""):
    ctx = ac.context(company, canteen, need_site=False)
    date = getdate(day) if day else ctx.today
    model = {}
    progress = {}
    if ctx.id:
        model = authorized(
            lambda: home.dashboard(
                service_date=str(date), company=company, canteen=canteen
            )
        )
        if model.get("canteen") != ctx.id:
            model = {}
        progress = authorized(
            lambda: weekly_progress.snapshot(ctx.id, str(window(date)[0]))
        )
    return dict(
        areas=areas(ctx),
        organization=organization.capabilities(company,ctx.roles,ctx.admin,ctx.denied),
        supplier=_supplier(ctx),
        mobile=_mobile(ctx),
        publishing=_publishing(ctx),
        date=str(date),
        now=str(ctx.now)[:19],
        reports=reports.catalog(ctx),
        registers=registers.catalog(ctx),
        procure=buyer(ctx),
        accounts=bool(ctx.admin and (model.get("can_manage_accounts") or not ctx.id)),
        menus=school_menus.can_manage(frappe.session.user),
        **{key: queue(model, key) for key in ("todos", "waiting", "completed")},
        note=model.get("note", ""),
        days=model.get("days", []),
        safety=safety(ctx, date),
        nodes=[
            {k: d.get(k) for k in ("key", "title", "label", "role", "state")}
            for d in progress.get("nodes", [])
        ],
    )


def stage(ctx, week):
    mr = week.material_request
    if not mr:
        return dict(stage="待生成申请", quotes=[], next_step="按带量食谱生成申请草稿")
    c.permission(frappe.db.exists("Material Request", dict(company=ctx.co, name=mr)))
    state = request_progress.detail(mr)
    c.require(state and state["company"] == ctx.co, "请核对采购申请权限及食谱关联")
    return dict(
        stage=state["stage"],
        next_step=state["next_step"],
        quotes=state["quotes"],
        order=state["links"]["order"],
        reuse=bool(
            state["quotes"]
            and ac.can(ctx, [r.BUYER], "DocType:Supplier")
            and frappe.has_permission("Purchase Order", "create")
        ),
    )


@frappe.whitelist(methods=["GET"])
def plans(company, canteen, start, end):
    ctx = ac.context(company, canteen)
    c.permission(buyer(ctx))
    q = reports.query(ctx, start, end, "plans")
    result = []
    for w in reports.weeks(ctx, q.start, q.end):
        info = stage(ctx, w)
        result.append(
            dict(
                week=w.name,
                day=str(w.week_start),
                request=w.material_request or "",
                **info,
            )
        )
    return result


@frappe.whitelist(methods=["POST"])
def procure(
    company, canteen, week, request="", quotation="", arrival="", source="", selected=""
):
    ctx = ac.context(company, canteen)
    c.permission(buyer(ctx))
    doc = ac.scoped_week(ctx, text(week, 140, True))
    c.require(
        doc.docstatus == 1 and (doc.material_request or "") == request,
        "食谱或申请已变化，请刷新",
    )
    if not request:
        c.permission(frappe.has_permission("Material Request", "create"))
        result = meal_procurement.create_material_request(doc.name)
        return dict(
            doctype="Material Request",
            name=result["material_request"],
            created=result["created"],
        )
    c.permission(frappe.has_permission("Purchase Order", "create"))
    c.require(
        any(quote["name"] == quotation for quote in stage(ctx, doc)["quotes"]),
        "请选择关联且已确认的报价",
    )
    draft = (
        copy_order(
            ctx, doc, request, quotation, arrival, text(source, 140, True), selected
        )
        if source
        else request_progress.make_order(
            request, quotation, arrival_date=arrival or None
        )
    )
    return dict(
        doctype="Purchase Order", name=draft["purchase_order"], created=draft["created"]
    )


def _copy_lines(ctx, doc, request, quotation, source):
    """Only reuse the supplier and food mix. Never reuse old quantities, dates or approvals."""
    from tongjianyun import meal_purchasing as buying

    c.permission(
        ac.can(ctx, [r.BUYER], "DocType:Supplier")
        and frappe.has_permission("Purchase Order", "create")
    )
    c.permission(source in registers.options(ctx, "review")["order"])
    old = frappe.get_doc("Purchase Order", source)
    old.check_permission("read")
    quote = frappe.get_doc("Supplier Quotation", quotation)
    quote.check_permission("read")
    c.require(
        old.company == ctx.co == quote.company
        and old.docstatus == 1
        and old.supplier == quote.supplier,
        "请选择与当前报价同一供应商的已提交订单",
    )
    material = frappe.get_doc("Material Request", request)
    material.check_permission("read")
    candidate = request_progress._quote_candidate(
        quote,
        [row for row in quote.items if row.material_request == request],
        request_progress._outstanding_rows(material.items),
        set(),
        ctx.today,
    )
    c.require(candidate, "请刷新后重新核对报价")
    keys = set(candidate["source_rows"])
    foods = {(r.item_code, r.uom) for r in old.items}
    valid = [
        r
        for r in buying.purchase_order_candidates(doc.name)
        if r["source_row"] in keys and (r["item_code"], r["uom"]) in foods
    ]
    c.require(valid, "原单品种与本次待采购明细没有匹配项，请核对单位和已下单数量。")
    return quote.supplier, frappe.parse_json(frappe.as_json(valid))


@frappe.whitelist(methods=["GET"])
def history(company, canteen, week, request, quotation, source=""):
    ctx = ac.context(company, canteen)
    c.permission(
        buyer(ctx)
        and ac.can(ctx, [r.BUYER], "DocType:Supplier")
        and frappe.has_permission("Purchase Order", "create")
    )
    doc = ac.scoped_week(ctx, text(week, 140, True))
    c.require(
        doc.docstatus == 1
        and request
        and doc.material_request == request
        and any(x["name"] == quotation for x in stage(ctx, doc)["quotes"]),
        "请核对已确认报价",
    )
    if source:
        _, lines = _copy_lines(ctx, doc, request, quotation, source)
        return dict(rows=lines)
    quote = frappe.get_doc("Supplier Quotation", quotation)
    quote.check_permission("read")
    valid = registers.options(ctx, "review")["order"]
    matches = frappe.get_list(
        "Purchase Order",
        filters=dict(company=company, supplier=quote.supplier, docstatus=1),
        fields=["name", "transaction_date"],
        order_by="transaction_date desc",
        limit_page_length=0,
    )
    return dict(
        orders={
            r.name: f"{r.name} · {r.transaction_date}"
            for r in matches
            if r.name in valid
        }
    )


def copy_order(ctx, doc, request, quotation, arrival, source, selected):
    from tongjianyun import meal_purchasing as buying
    from tongjianyun.tongjianyun_supervision import directory

    supplier, lines = _copy_lines(ctx, doc, request, quotation, source)
    c.require(
        frappe.parse_json(selected) == lines, "采购需求已改变，请重新预览历史单据"
    )
    if any(getdate(row["schedule_date"]) < ctx.today for row in lines):
        c.require(
            arrival and getdate(arrival) >= ctx.today, "请填写与供应商确认的预计到货日"
        )
    draft = buying.create_purchase_order_draft(
        doc.name,
        supplier,
        [x["source_row"] for x in lines],
        material_request=request,
        past_due_arrival=arrival or None,
    )
    if draft["created"]:
        buying.apply_supplier_quotation(draft["purchase_order"], quotation)
        directory._event(
            "本校复用历史采购品种", draft["purchase_order"], source, ctx.co
        )
    return draft
