"""Buyer-facing meal RFQs and comparable supplier offers."""
from collections import Counter, defaultdict
from datetime import timedelta
from types import SimpleNamespace

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import add_months, cint, flt, get_datetime, getdate, now_datetime

from tongjianyun import meal_purchasing
from tongjianyun.canteen_ops import purchasing, request_progress
from tongjianyun.canteen_ops.common import CANTEEN, DISPATCH, WEEK, linked, permission, require
from tongjianyun.canteen_ops.purchase_order_board import visible

RFQ, QUOTE, PO = purchasing.RFQ, purchasing.QUOTE, purchasing.ORDER
CUTOFF, CLOSED, RULE = "custom_tjy_quote_deadline", "custom_tjy_inquiry_closed", "custom_tjy_comparison_rule"
AWARD = "custom_tjy_awarded_quote"
RULES = ("同量低价优先", "有效期优先")
EPS = 1e-8


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    fields = [dict(fieldname=CUTOFF, label="报价截止时间", fieldtype="Datetime", insert_after="schedule_date"),
              dict(fieldname=CLOSED, label="询价已关闭", fieldtype="Check", hidden=1, read_only=1),
              dict(fieldname=AWARD, label="选定供应商报价", fieldtype="Link", options=QUOTE, read_only=1, hidden=1),
              dict(fieldname=RULE, label="比价规则", fieldtype="Select", options="\n".join(RULES), read_only=1, hidden=1)]
    missing = [dict(f, no_copy=1, module="Tongjianyun") for f in fields if not frappe.get_meta(RFQ).has_field(f["fieldname"])]
    if missing:
        create_custom_fields({RFQ: missing}, update=False)
    name = "meal-quote-review"
    page = frappe.db.get_value("Page", name, ["module", "standard"], as_dict=True)
    require(not page or (page.module=="Tongjianyun" and page.standard=="Yes"), "报价审核页面与自定义页面重名，请核对。")
    if not page:
        frappe.reload_doc("tongjianyun", "page", "meal_quote_review", force=True)


def accepting(doc):
    return not doc.get(CLOSED) and not doc.get(AWARD) and (not doc.get(CUTOFF) or get_datetime(doc.get(CUTOFF)) >= now_datetime())


def guard_new_quote(doc, method=None):
    for name in sorted({line.request_for_quotation for line in doc.items if line.request_for_quotation}):
        rfq = frappe.get_doc(RFQ, name, for_update=True)
        require(accepting(rfq), "询价已关闭或已过报价截止时间。")


def validate_rfq(doc, method=None):
    from tongjianyun.tongjianyun_supervision import admission_rules
    admission_rules.rfq(doc)
    old = doc.get_doc_before_save()
    for field in (CLOSED, RULE, AWARD):
        previous = old.get(field) if old else None
        default = RULES[0] if field == RULE else 0 if field == CLOSED else ""
        require((doc.get(field) or default) == (previous or default), "请在食材询价详情中办理关闭或调整比价规则。")
    if doc.get(CUTOFF) and doc.transaction_date:
        require(getdate(doc.get(CUTOFF)) >= getdate(doc.transaction_date), "报价截止时间不能早于询价日期。")


class _InquirySummary(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)


def _page_docs(page):
    # The parent page has already passed Desk permissions. Fetch only the columns used on the list.
    if not page:
        return
    docs = {row.name: _InquirySummary(**row, items=[], suppliers=[]) for row in page}
    for child, field, columns in (
        ("Request for Quotation Item", "items", ["name", "item_code", "item_name", "material_request",
            "material_request_item", "schedule_date", "stock_uom", "stock_qty"]),
        ("Request for Quotation Supplier", "suppliers", ["supplier", "supplier_name"]),
    ):
        rows = frappe.get_all(child, filters={"parent": ["in", list(docs)], "parenttype": RFQ, "parentfield": field},
                              fields=["parent", *columns], order_by="parent, idx")
        for row in rows:
            getattr(docs[row.parent], field).append(row)
    yield from docs.values()


def source_info(doc, *, summary=False):
    requests = sorted({line.material_request for line in doc.items if line.material_request})
    handoffs = (visible(DISPATCH, {"material_request": ["in", requests], "company": doc.company, "docstatus": 1},
                        ["name", "canteen", "material_request", "meal_adjustment"]) if requests else [])
    sites = {d.canteen for d in handoffs if d.canteen}
    source = "单餐变更" if any(d.meal_adjustment for d in handoffs) else "食谱计划"
    source_order = doc.custom_tjy_source_order
    if source_order:
        orders = visible(PO, {"name": source_order, "company": doc.company, "custom_meal_week": ["is", "set"]},
                         ["name", "custom_meal_week"])
        if orders:
            source = "采购订单"
            if not sites:
                weeks = visible(WEEK, {"name": orders[0].custom_meal_week, "company": doc.company}, ["custom_tjy_canteen"])
                sites.update(w.custom_tjy_canteen for w in weeks if w.custom_tjy_canteen)
        elif not handoffs:
            return None
    elif not handoffs:
        return None
    canteens = visible(CANTEEN, {"name": ["in", sorted(sites)], "company": doc.company}, ["name", "canteen_name"]) if sites else []
    site = canteens[0] if len(canteens) == 1 else None
    return frappe._dict(source=source, canteen=site.name if site else None, site=site.canteen_name if site else doc.company,
                        requests=[] if summary else sorted({d.material_request for d in handoffs if frappe.has_permission(purchasing.REQUEST,"read",doc=d.material_request)}))


def buyer_access():
    permission(frappe.session.user != "Guest" and
               frappe.get_cached_value("User", frappe.session.user, "user_type") == "System User",
               "供应商请在供应商门户办理自己的询价。")


def inquiry(name, write=False, lock=False):
    buyer_access()
    doc = linked(RFQ, name, "write" if write else "read", lock=lock)
    info = source_info(doc)
    require(info, "请选择本园可访问的膳食询价。")
    return doc, info


def basket(items, offered):
    """A quote is comparable only when a single price covers each requested line."""
    by_id = {x.name: x for x in items}
    by_source = defaultdict(list)
    for x in items:
        if x.material_request_item:
            by_source[x.material_request_item].append(x)
    rates, duplicated = {}, set()
    for x in offered:
        target = by_id.get(x.request_for_quotation_item)
        if not target and not x.request_for_quotation_item and len(by_source[x.material_request_item]) == 1:
            target = by_source[x.material_request_item][0]
        if not target or target.item_code != x.item_code or target.stock_uom != x.stock_uom:
            continue
        rate = purchasing.comparable_rate(x)
        if rate is None or flt(rate) < 0 or flt(x.stock_qty) + EPS < flt(target.stock_qty) or flt(target.stock_qty) <= 0:
            continue
        if target.name in rates:
            duplicated.add(target.name)
        rates[target.name] = float(rate)
    for key in duplicated:
        rates.pop(key, None)
    total = sum(rates[x.name] * flt(x.stock_qty) for x in items) if items and len(rates) == len(items) else None
    return rates, total


def market_history(doc):
    end = getdate(doc.transaction_date)
    start = getdate(add_months(end, -3))
    codes = list({x.item_code for x in doc.items})
    filters = [[PO, "company", "=", doc.company], [PO, "docstatus", "=", 1], [PO, "custom_meal_week", "is", "set"],
               [PO, "transaction_date", "between", [start, end - timedelta(days=1)]], [PO+" Item","item_code","in",codes]]
    parents = (frappe.get_list(PO, filters=filters, fields=["name","transaction_date"], distinct=True, limit_page_length=0)
               if codes and frappe.has_permission(PO,"read") else [])
    dates = {p.name: str(p.transaction_date)[:7] for p in parents if p.name != doc.custom_tjy_source_order}
    sums = defaultdict(lambda: [0., 0.])
    if dates:
        for line in frappe.get_all(PO+" Item", filters={"parenttype":PO,"parent":["in",list(dates)],"item_code":["in",codes]},
                                fields=["parent","item_code","stock_uom","stock_qty","conversion_factor","base_net_rate"]):
            price = purchasing.comparable_rate(line)
            if price is None or price < 0 or flt(line.stock_qty) <= 0:
                continue
            for bucket in (dates[line.parent], "mean"):
                totals = sums[(line.item_code,line.stock_uom,bucket)]
                totals[0] += float(price) * flt(line.stock_qty)
                totals[1] += flt(line.stock_qty)
    return {key: amount / qty for key, (amount, qty) in sums.items()}


def offers(doc):
    rows = (frappe.get_list(QUOTE, filters=[[QUOTE+" Item","request_for_quotation","=",doc.name],
             [QUOTE,"company","=",doc.company],[QUOTE,"docstatus","<",2]], fields=["name","supplier","supplier_name",
             "valid_till","docstatus","transaction_date","creation","status"], distinct=True, limit_page_length=0)
             if frappe.has_permission(QUOTE,"read") else [])
    invited = {s.supplier for s in doc.suppliers}
    rows = [r for r in rows if r.supplier in invited]
    grouped = defaultdict(list)
    if rows:
        for line in frappe.get_all(QUOTE+" Item", filters={"parenttype":QUOTE,"parent":["in",[r.name for r in rows]],
                "request_for_quotation":doc.name}, fields=["name","parent","item_code","stock_uom","stock_qty","conversion_factor",
                "base_net_rate","material_request_item","request_for_quotation_item"]):
            grouped[line.parent].append(line)
    return rows, grouped


def project(doc, info, detailed=False):
    quotes, grouped = offers(doc)
    from tongjianyun.canteen_ops.quotation_review import returned
    waiting = returned([q.name for q in quotes if not q.docstatus])
    quote_items = {line.name for lines in grouped.values() for line in lines}
    po_links = frappe.get_list(PO, filters=[[PO+" Item","supplier_quotation_item","in",sorted(quote_items)],
                           [PO,"company","=",doc.company],[PO,"docstatus","<",2]], fields=["name","docstatus","transaction_date"], distinct=True, limit_page_length=0) if quote_items and frappe.has_permission(PO,"read") else []
    today = getdate()
    pricing_day = min((getdate(p.transaction_date) for p in po_links), default=today)
    from tongjianyun.tongjianyun_supervision.admission_rules import unavailable
    blocked = unavailable(doc.company, (q.supplier for q in quotes), info.canteen, doc.transaction_date)
    selected = []
    submitted_rates = defaultdict(list)
    for q in quotes:
        rates, total = basket(doc.items, grouped[q.name])
        q.amount, q.covered = total, len(rates)
        q.approved = q.docstatus == 1
        q.admission_issue = blocked.get(q.supplier, "")
        q.current = bool(q.valid_till and getdate(q.valid_till) >= today and getdate(q.transaction_date) <= today
                         and q.status not in ("Expired", "Stopped"))
        comparable = q.approved and (q.current or (bool(po_links) and q.valid_till and
                     getdate(q.transaction_date) <= pricing_day <= getdate(q.valid_till)) or q.name == doc.get(AWARD))
        if q.admission_issue and not po_links:
            comparable = False
        if comparable:
            for key, price in rates.items():
                submitted_rates[key].append(price)
        if comparable and total is not None:
            selected.append(q)
        q.returned = q.name in waiting
        q.reviewable = bool(detailed and not q.returned and not doc.get(CLOSED) and not q.docstatus and frappe.has_permission(QUOTE,"submit",doc=q.name))
    selected.sort(key=lambda q:(q.amount,q.name))
    low, high = (selected[0].amount, selected[-1].amount) if selected else (None, None)
    rule = doc.get(RULE) or RULES[0]
    if rule == RULES[1]:
        selected.sort(key=lambda q: -getdate(q.valid_till).toordinal())
    for q in quotes:
        q.score = round(100*low/q.amount,1) if q in selected and q.amount else (100 if q in selected else None)
    hist = market_history(doc)
    materials, reference, full = {}, 0., bool(doc.items)
    for line in doc.items:
        key = (line.item_code,line.stock_uom)
        avg = hist.get((*key,"mean"))
        full = full and avg is not None
        reference += (avg or 0) * flt(line.stock_qty)
        if key not in materials:
            materials[key] = frappe._dict(code=line.item_code,title=line.item_name or line.item_code,unit=line.stock_uom,
                mean=avg, months=sorted([[m,v] for (code,u,m),v in hist.items() if (code,u)==key and m!="mean"]), low=None)
        rates = submitted_rates[line.name]
        if rates:
            prev = materials[key].low
            materials[key].low = min(rates) if prev is None else min(prev,min(rates))
    delta = reference-low if full and low is not None else None
    count = len({s.supplier for s in doc.suppliers if s.supplier})
    received = len({q.supplier for q in quotes})
    closed = doc.docstatus==2 or bool(doc.get(CLOSED))
    stage = ("已关闭" if closed else "已转采购订单" if po_links else "草稿" if not doc.docstatus else
             "已完成" if doc.get(AWARD) else "待评审" if quotes and (received==count or not accepting(doc)) else
             "已截止" if not accepting(doc) else "进行中")
    r = frappe._dict(name=doc.name,title=doc.subject or doc.title or "食材询价",company=doc.company,source=info.source,
        site=info.site,canteen=info.canteen,date=doc.transaction_date,need=min((x.schedule_date for x in doc.items if x.schedule_date),default=doc.schedule_date),
        deadline=doc.get(CUTOFF), overdue=not accepting(doc),stage=stage,docstatus=doc.docstatus,
        currency=frappe.get_cached_value("Company",doc.company,"default_currency"),count=count,received=received,total=len(doc.items),
        low=low,high=high,reference=reference if full else None,saving=delta,pct=100*delta/reference if delta is not None and reference else None,
        materials=list(materials.values()),suppliers=[s.supplier_name or s.supplier for s in doc.suppliers],rule=rule)
    if detailed:
        recommended = next((q.name for q in selected if not q.admission_issue), None)
        for q in quotes:
            q.recommended = q.name == recommended
        r.update(dict(quotes=sorted(quotes,key=lambda q:(not q.recommended,q.amount is None,q.amount or 0,q.name)),
            lines=[dict(code=line.item_code, title=line.item_name or line.item_code, qty=line.qty, unit=line.uom,
                        factor=line.conversion_factor, date=line.schedule_date) for line in doc.items],
            orders=[p.name for p in po_links], requests=info.requests, source_order=doc.custom_tjy_source_order,
            invited=[dict(name=s.supplier,title=s.supplier_name or s.supplier,emailed=bool(s.email_sent),
                          mail_enabled=bool((s.email_id or "").strip() and s.send_email)) for s in doc.suppliers],closed=bool(doc.get(CLOSED)), award=next((q.name for q in quotes if q.name==doc.get(AWARD)),None),
            writable=doc.has_permission("write"), manage=doc.has_permission("write") and meal_purchasing._can_review(doc.company),
            can_submit=doc.docstatus==0 and doc.has_permission("submit"),can_order=frappe.has_permission(PO,"create") and not any(q.name==doc.get(AWARD) and q.admission_issue for q in quotes),
            phase=4 if po_links or stage=="已完成" else 3 if quotes and any(q.approved for q in quotes) else 2 if doc.docstatus==1 else 0))
        r.step_dates = [doc.creation, None, min((q.creation for q in quotes), default=None), None, None]
        r.history=[dict(label="创建询价",at=doc.creation,ref=doc.name)]
        r.history.extend(dict(label="收到供应商报价",at=q.creation,ref=q.name) for q in quotes)
        r.history.extend(dict(label="采购订单创建",at=frappe.get_cached_value(PO,p.name,"creation"),ref=p.name) for p in po_links)
        for c in frappe.get_all("Comment",filters={"reference_doctype":RFQ,"reference_name":doc.name,"comment_type":"Workflow"},
                                fields=["content","creation"]):
            label = frappe.utils.strip_html(c.content)
            r.history.append(dict(label=label,at=c.creation,ref=doc.name))
            for idx, prefix in [(1,"发送报价邀请"),(3,"审核供应商报价"),(4,"确定评审结果")]:
                if label.startswith(prefix):
                    r.step_dates[idx] = max(c.creation, r.step_dates[idx] or c.creation)
        r.history.sort(key=lambda h:str(h["at"]),reverse=True)
    return r

@frappe.whitelist()
def board(filters=None, search="", canteen=None, source=None, start=None, end=None,
          due_start=None, due_end=None, stage=None, rising=0, offset=0, limit=20):
    buyer_access()
    filters = frappe.parse_json(filters) if filters else []
    allowed = set(get_permitted_fields(RFQ)) | {"name","owner","creation","modified","docstatus"}
    require(isinstance(filters,list) and all(isinstance(f,list) and len(f)==4 and f[0]==RFQ and f[1] in allowed
                                            for f in filters), "请使用询价单的筛选字段。")
    scope = list(filters)
    for field, a, b in [("transaction_date",start,end),(CUTOFF,due_start,due_end)]:
        require(not a or not b or getdate(a)<=getdate(b), "结束日期不能早于开始日期。")
        if a:
            scope.append([RFQ,field,">=",getdate(a)])
        if b:
            scope.append([RFQ,field,"<",getdate(b)+timedelta(days=1)])
    search = str(search or "").strip().casefold()
    offset, limit = max(0,cint(offset)), cint(limit) if cint(limit) in (10,20,50,100) else 20
    rows, sites, counts, trends, alerts = [], {}, Counter(), {}, {}
    total = cursor = 0
    while True:
        page = frappe.get_list(RFQ, filters=scope, fields=["name", "company", "subject", "title", "schedule_date",
                               "transaction_date", "docstatus", "custom_tjy_source_order", CUTOFF, CLOSED, AWARD, RULE],
                               order_by="transaction_date desc, creation desc, name desc",
                               limit_start=cursor, limit_page_length=80)
        for doc in _page_docs(page):
            info = source_info(doc, summary=True)
            if not info:
                continue
            site = info.canteen or doc.company
            sites[site] = info.site
            if canteen and site!=canteen or source and source!=info.source:
                continue
            if search and not any(search in str(value or "").casefold() for value in (
                    doc.name, doc.title, doc.subject, *(x.item_name for x in doc.items), *(x.item_code for x in doc.items),
                    *(x.supplier for x in doc.suppliers), *(x.supplier_name for x in doc.suppliers))):
                continue
            r = project(doc,info)
            up = False
            for item in r.pop("materials"):
                key = (doc.company,item.code,item.unit)
                if item.low is None:
                    continue
                if item.mean and item.low>item.mean+EPS:
                    up = True
                    alerts.setdefault(key,dict(name=r.name,title=item.title,pct=(item.low/item.mean-1)*100))
                if key not in trends:
                    trends[key]=dict(item,company=doc.company,currency=r.currency)
            if cint(rising) and not up:
                continue
            counts.update(["全部",r.stage])
            if stage and stage not in ("全部",r.stage):
                continue
            if offset<=total<offset+limit:
                rows.append(r)
            total+=1
        if len(page)<80:
            break
        cursor+=len(page)
    trend = max(trends.values(),key=lambda x:len(x["months"]),default=None)
    return dict(rows=rows,total=total,counts=dict(counts),sites=sites,trend=trend,
                alerts=sorted(alerts.values(),key=lambda x:-x["pct"]),create=frappe.has_permission(RFQ,"create"),
                export=frappe.has_permission(RFQ,"export"))


@frappe.whitelist()
def detail(name):
    from tongjianyun.canteen_ops.quote_channels import channel, portal_suppliers

    doc, info = inquiry(name)
    result = project(doc, info, detailed=True)
    invited = {s.supplier for s in doc.suppliers if s.supplier}
    portals = portal_suppliers(invited)
    answered = {q.supplier for q in result.quotes}
    readable = {r.name for r in visible("Supplier", {"name": ["in", sorted(invited)]}, ["name"])} if invited else set()
    for row, raw in zip(result.invited, doc.suppliers, strict=True):
        row["readable"] = raw.supplier in readable
        row["channel"] = channel(portal=raw.supplier in portals, email=bool((raw.email_id or "").strip()),
                                 enabled=raw.send_email, sent=raw.email_sent, answered=raw.supplier in answered)
    return result


@frappe.whitelist(methods=["POST"])
def decide(name, action, quotation=None, rule=None):
    doc, info = inquiry(name,write=True,lock=True)
    require(doc.docstatus==1,"请先提交询价。")
    meal_purchasing._manager(doc.company)
    d = project(doc,info,detailed=True)
    require(not d.orders,"已有采购订单的询价不能再变更评审结果。")
    if action=="reopen":
        require(d.closed,"当前询价未关闭。")
        doc.db_set(CLOSED,0)
        note = "重新开启询价"
    else:
        require(not d.closed,"询价已关闭。")
        if action=="close":
            doc.db_set(CLOSED,1)
            note = "关闭询价"
        elif action=="rule":
            require(rule in RULES and not doc.get(AWARD),"请在定标前选择有效比价规则。")
            if d.rule==rule:
                return doc.name
            doc.db_set(RULE,rule)
            note = "调整比价规则 · "+rule
        elif action=="award":
            q = next((q for q in d.quotes if q.name==quotation),None)
            require(q and q.approved and q.current and q.amount is not None,"请选择已审核、有效且覆盖全部需求的报价。")
            if doc.get(AWARD)==q.name:
                return doc.name
            from tongjianyun.tongjianyun_supervision import admission_rules
            admission_rules.rfq(doc, [q.supplier])
            doc.db_set(AWARD,q.name)
            note = "确定评审结果 · "+q.name
        else:
            frappe.throw("请选择有效的评审动作。")
    doc.add_comment("Workflow",frappe.utils.escape_html(note))
    return doc.name


@frappe.whitelist(methods=["POST"])
def review_quote(name, quotation):
    # Older clients must reload the full review basis before making a decision.
    frappe.throw("请在「供应商报价审核」中核对明细并填写审核意见。")


@frappe.whitelist(methods=["POST"])
def invite(name):
    doc, info = inquiry(name,write=True,lock=True)
    require(doc.docstatus==1 and accepting(doc) and not doc.get(AWARD),"请在报价期内办理邀请。")
    require(not project(doc,info,detailed=True).orders, "已转采购订单的询价不能再次邀请报价。")
    quotes, _ = offers(doc)
    answered = {q.supplier for q in quotes}
    # Native sending also creates the supplier's portal contact. Only include unsent, configured recipients.
    pending = [s for s in doc.suppliers if s.send_email and (s.email_id or "").strip() and not s.email_sent and s.supplier not in answered]
    require(pending,"没有可发送的邀请。请在询价详情核对受邀供应商的门户账号和邮箱。")
    from tongjianyun.tongjianyun_supervision import admission_rules
    admission_rules.rfq(doc, [row.supplier for row in pending])
    pending_names = {row.name for row in pending}
    for row in doc.suppliers:
        if row.name not in pending_names:
            row.send_email = 0
    doc.send_to_supplier()
    doc.add_comment("Workflow",f"发送报价邀请 · {len(pending)} 家")
    return len(pending)


def _order_plan(name, quotation, *, lock):
    doc, info = inquiry(name, lock=lock)
    require(doc.docstatus == 1 and not doc.get(CLOSED), "请选择已提交且开放的询价。")
    if quotation is not None:
        require(quotation and quotation == doc.get(AWARD), "选定报价已变化，请刷新后核对。")
    detail = project(doc, info, detailed=True)
    if detail.orders:
        return detail.orders, None, {}
    winner = next((q for q in detail.quotes if q.name == doc.get(AWARD)), None)
    require(winner and winner.approved and winner.current and winner.amount is not None,
            "请先确定仍有效的评审结果。")
    if doc.custom_tjy_source_order:
        return [], (doc.custom_tjy_source_order, winner.name), {}
    # Match the actual unordered request rows, excluding items reserved by other drafts.
    candidates = {}
    for req in info.requests:
        state = request_progress.detail(req)
        if state:
            for offer in state["quotes"]:
                if offer["name"] == winner.name:
                    candidates[req] = offer
                    break
    require(candidates, "此报价没有可转单的剩余申请明细，请核对采购申请和已生成的订单。")
    return [], None, candidates


@frappe.whitelist(methods=["GET"])
def order_preview(name: str, quotation: str):
    permission(frappe.has_permission(PO, "create"))
    orders, source, candidates = _order_plan(name, quotation, lock=False)
    return dict(orders=orders, source_order=bool(source), today=getdate(),
                rows=sum(q["rows"] for q in candidates.values()),
                past_due=sum(q["past_due"] for q in candidates.values()))


@frappe.whitelist(methods=["POST"])
def convert(name, arrival_date=None, quotation=None):
    orders, source, candidates = _order_plan(name, quotation, lock=True)
    if orders:
        return orders
    if source:
        order, winner = source
        meal_purchasing.apply_supplier_quotation(order, winner)
        return [order]
    return [request_progress.make_order(req, offer["name"], arrival_date)["purchase_order"]
            for req, offer in candidates.items()]


@frappe.whitelist(methods=["POST"])
def set_deadline(name, deadline):
    doc, info = inquiry(name,write=True,lock=True)
    meal_purchasing._manager(doc.company)
    require(doc.docstatus==1 and not doc.get(CLOSED) and not doc.get(AWARD),"请选择尚未结束的询价。")
    d = project(doc,info,detailed=True)
    require(not d.orders,"已关联采购订单的询价不能调整报价截止时间。")
    require(deadline and get_datetime(deadline)>now_datetime() and getdate(deadline)>=getdate(doc.transaction_date),
            "请选择询价日期之后的未来截止时间。")
    doc.db_set(CUTOFF,get_datetime(deadline))
    doc.add_comment("Workflow","设置报价截止 · "+str(get_datetime(deadline)))
    return doc.name
