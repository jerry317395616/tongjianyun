"""School-side review of native supplier quotations. No email, order or automatic award."""
from collections import defaultdict
from contextvars import ContextVar
from datetime import timedelta
import hashlib
import json
from statistics import median

import frappe
from frappe.utils import flt, getdate, strip_html

from tongjianyun import meal_purchasing
from tongjianyun.canteen_ops import common as c, inquiry_board as ib, purchasing

LOG = "Tongjianyun Quotation Review"
RETURN, SENT, APPROVE, NOTE = "退回修改", "重新报送", "审核通过", "暂存意见"
_CHANGE = ContextVar("quotation_review_change", default=None)


def latest(names):
    if not names:
        return {}
    result = {}
    for log in frappe.get_all(LOG, filters={"quotation": ["in", list(names)], "operation": ["!=", NOTE]},
                              fields=["name", "quotation", "operation", "creation"], order_by="creation desc, name desc"):
        result.setdefault(log.quotation, log)
    return result


def returned(names):
    return {name for name, log in latest(names).items() if log.operation == RETURN}


def _write(q, rfq, action, note, **evidence):
    frappe.get_doc(dict(doctype=LOG, quotation=q.name, inquiry=rfq.name, operation=action, note=note,
                        evidence=frappe.as_json(evidence))).insert(ignore_permissions=True)


def _save(q, *, submit=False):
    token = _CHANGE.set(q)
    try:
        if submit:
            q.submit()
        else:
            q.save(ignore_permissions=True)
    finally:
        _CHANGE.reset(token)


def protect_returned(doc, method=None):
    if _CHANGE.get() is doc or doc.is_new():
        return
    if doc.name in returned([doc.name]):
        frappe.throw("此报价已退回，请由关联供应商在门户修改并重新报送。")


def check_submission(doc):
    c.require(_CHANGE.get() is doc, "请在「采购验收 → 供应商报价审核」核对明细后审核通过。")


def _staff():
    ib.buyer_access()
    c.permission(not c.restricted_supplier() and frappe.has_permission(ib.QUOTE, "read")
                 and frappe.has_permission(ib.RFQ, "read"))


def _pair(name, lock=False):
    _staff()
    c.permission(isinstance(name, str) and 0 < len(name) <= 140)
    q = c.linked(ib.QUOTE, name)
    keys = {i.request_for_quotation for i in q.items}
    c.require(len(keys) == 1 and all(keys), "请选择来自同一张食材询价单的报价。")
    rfq, info = ib.inquiry(next(iter(keys)), lock=lock)
    if lock:
        q = c.linked(ib.QUOTE, name, lock=True)
    c.permission(info.canteen and q.company == rfq.company and q.supplier in {s.supplier for s in rfq.suppliers}
                 and {i.request_for_quotation for i in q.items} == {rfq.name})
    site = c.linked(c.CANTEEN, info.canteen)
    c.permission(site.company == rfq.company)
    c.require(q.docstatus != 2 and rfq.docstatus == 1, "报价已撤销或询价单未生效，请刷新。")
    return q, rfq, site


def _status(docstatus, back, closed, award, name):
    if award == name:
        return "已选定"
    if docstatus == 1:
        return "已审核"
    if closed or award:
        return "已结束"
    return "待重报" if back else "待审核"


@frappe.whitelist(methods=["GET"])
def queue():
    _staff()
    offers = frappe.get_list(ib.QUOTE, filters={"docstatus": ["<", 2]}, fields=[
        "name", "company", "supplier", "supplier_name", "docstatus", "transaction_date", "valid_till",
        "currency", "net_total", "modified"], order_by="modified desc", limit_page_length=0)
    names = [q.name for q in offers if frappe.has_permission(ib.QUOTE, "read", doc=q.name)]
    if not names:
        return []
    sources = defaultdict(list)
    for row in frappe.get_all(ib.QUOTE+" Item", filters={"parenttype": ib.QUOTE, "parent": ["in", names],
                              "parentfield": "items"}, fields=["parent", "request_for_quotation"]):
        sources[row.parent].append(row.request_for_quotation)
    back = returned(names)
    cache, result, references, policies = {}, [], {}, {}
    today = getdate()
    for q in offers:
        keys = set(sources[q.name])
        if len(keys) != 1 or not all(keys):
            continue
        key = keys.pop()
        if key not in cache:
            cache[key] = None
            if frappe.has_permission(ib.RFQ, "read", doc=key):
                rfq = frappe.get_doc(ib.RFQ, key)
                info = ib.source_info(rfq, summary=True)
                if (rfq.docstatus == 1 and info and info.canteen
                        and frappe.has_permission(c.CANTEEN, "read", doc=info.canteen)):
                    cache[key] = (rfq, info)
        if not cache[key]:
            continue
        rfq, info = cache[key]
        if q.company != rfq.company or q.supplier not in {s.supplier for s in rfq.suppliers}:
            continue
        q.update(dict(inquiry=key, title=rfq.subject or key, canteen=info.site, lines=len(sources[q.name]),
                      state=_status(q.docstatus, q.name in back, rfq.get(ib.CLOSED), rfq.get(ib.AWARD), q.name),
                      expiring=bool(q.valid_till and today <= getdate(q.valid_till) <= today + timedelta(days=3)),
                      expired=bool(q.valid_till and getdate(q.valid_till) < today)))
        q.flagged = 0
        if q.state == "待审核":
            if info.canteen not in policies:
                policies[info.canteen] = c.active_policy(info.canteen, today, required=False)
            doc = frappe.get_doc(ib.QUOTE, q.name)
            basis = (key, str(q.transaction_date))
            if basis not in references:
                references[basis] = _history(doc, rfq)
            lines, _ = _lines(rfq, doc, references[basis], _limits(doc), policies[info.canteen])
            q.flagged = sum(bool(row["alerts"] or row["errors"]) for row in lines)
        result.append(q)
    return sorted(result, key=lambda q: (q.state != "待审核", str(q.valid_till or "")))


def _history(q, rfq):
    """Fetch visible submitted purchases once, never aggregate unlike stock units."""
    history = defaultdict(list)
    codes = list({i.item_code for i in rfq.items})
    day = getdate(q.transaction_date)
    if frappe.has_permission(ib.PO, "read"):
        parents = frappe.get_list(ib.PO, filters={"company": q.company, "docstatus": 1,
            "transaction_date": ["between", [day - timedelta(days=90), day]], "custom_meal_week": ["is", "set"]},
            fields=["name", "transaction_date"], order_by="transaction_date desc, creation desc",limit_page_length=0)
        dates = {o.name: str(o.transaction_date) for o in parents
                 if o.name != rfq.custom_tjy_source_order and frappe.has_permission(ib.PO, "read", doc=o.name)}
        if dates:
            for i in frappe.get_all("Purchase Order Item", filters={"parent": ["in", list(dates)],
                    "parenttype": ib.PO, "item_code": ["in", codes], "docstatus": 1},
                    fields=["parent", "item_code", "stock_uom", "base_net_rate", "conversion_factor"]):
                if flt(i.conversion_factor) > 0 and flt(i.base_net_rate) > 0:
                    history[i.item_code, i.stock_uom].append((dates[i.parent], float(purchasing.comparable_rate(i))))
    return history


def _limits(q):
    limits = defaultdict(list)
    day = getdate(q.transaction_date)
    if frappe.has_permission("Blanket Order", "read"):
        for doc in frappe.get_list("Blanket Order", filters={"company": q.company, "supplier": q.supplier,
                "docstatus": 1, "from_date": ["<=", day], "to_date": [">=", day]}, limit_page_length=0):
            if not frappe.has_permission("Blanket Order", "read", doc=doc.name):
                continue
            agreement = frappe.get_doc("Blanket Order", doc.name)
            if agreement.get("currency") and agreement.currency != q.currency:
                continue
            for line in agreement.items:
                if flt(line.rate) > 0:
                    limits[line.item_code, line.uom].append(flt(line.rate)*flt(q.conversion_rate or 1))
    return limits


def _metrics(rate, history, ceiling, deviation, premium):
    # None means no comparable observation. A genuine zero must be reviewed.
    history = sorted(history, key=lambda entry: entry[0], reverse=True)
    prior = history[0][1] if history else None
    mid = median(v for _, v in history) if history else None
    delta = 100 * (rate - mid) / mid if mid and rate is not None else None
    flags = []
    if rate == 0:
        flags.append("零价")
    if delta is not None and deviation and abs(delta) > deviation + 1e-8:
        flags.append("偏离历史价")
    if ceiling is not None and rate is not None and rate > ceiling*(1+premium/100) + 1e-8:
        flags.append("超协议限价")
    return dict(previous=prior, prior_date=history[0][0] if history else None, reference=mid, delta=delta,
                ceiling=ceiling, samples=len(history), alerts=flags)


def _lines(rfq, q, history, limits, policy):
    linked = defaultdict(list)
    rates, total = ib.basket(rfq.items, q.items)
    for line in q.items:
        linked[line.request_for_quotation_item].append(line)
    result = []
    for row in rfq.items:
        key = row.item_code, row.stock_uom
        rate = rates.get(row.name)
        factor = flt(row.conversion_factor)
        caps = limits.get((row.item_code, row.uom), [])
        ceiling = max(caps)/factor if caps and factor > 0 else None
        values = _metrics(rate, history.get(key, []), ceiling, flt(policy and policy.price_deviation),
                          flt(policy and policy.contract_deviation))
        faults = []
        offers = linked[row.name]
        if not offers and rate is None:
            faults.append("缺少报价")
        elif len(offers) > 1:
            faults.append("重复报价")
        elif rate is None or factor <= 0 or (offers and flt(offers[0].conversion_factor) <= 0):
            faults.append("数量、单位或价格不符")
        result.append(dict(id=row.name, idx=row.idx, code=row.item_code, title=row.item_name or row.item_code,
                           quantity=flt(row.stock_qty), unit=row.stock_uom, day=row.schedule_date or rfq.schedule_date,
                           rate=rate, amount=rate*flt(row.stock_qty) if rate is not None else None,
                           errors=faults, **values))
    from tongjianyun.tongjianyun_supervision.pricing_rules import quote_lines
    quote_lines(q, result)
    return result, total


def _timeline(q):
    logs = frappe.get_all(LOG, filters={"quotation": q.name}, fields=[
        "name", "operation", "owner", "creation", "note", "evidence"], order_by="creation desc, name desc")
    timeline, note, version = [], None, ""
    for log in logs:
        if log.operation == NOTE:
            if not timeline and note is None and log.owner == frappe.session.user:
                note = log.note
            continue
        data = json.loads(log.evidence or "{}")
        version = version or log.name
        timeline.append(dict(action=log.operation, at=log.creation, note=log.note,
                             by=frappe.get_cached_value("User", log.owner, "full_name") or "经办人",
                             items=data.get("items", []), changes=data.get("changes", []),
                             valid_till=data.get("valid_till")))
    timeline.append(dict(action="首次报送", at=q.creation, by=q.supplier_name or q.supplier))
    return timeline, note or "", version


def _details(q, rfq, site):
    history, limits = _history(q, rfq), _limits(q)
    policy = c.active_policy(site.name, getdate(), required=False)
    rows, total = _lines(rfq, q, history, limits, policy)
    timeline, note, version = _timeline(q)
    today = getdate()
    award = rfq.get(ib.AWARD)
    state = _status(q.docstatus, timeline[0]["action"] == RETURN, rfq.get(ib.CLOSED), award, q.name)
    problems = []
    if not q.valid_till or getdate(q.valid_till) < today or getdate(q.transaction_date) > today:
        problems.append("报价有效期缺失、已过期或尚未生效")
    if len(q.items) != len(rows) or total is None or any(i["errors"] for i in rows):
        problems.append("请核对报价覆盖范围、数量和计量单位")
    if q.status in ("Stopped", "Expired", "Cancelled"):
        problems.append("报价已停止或失效")
    bids, items = ib.offers(rfq)
    from tongjianyun.tongjianyun_supervision.admission_rules import unavailable
    blocked = unavailable(q.company, {q.supplier, *(b.supplier for b in bids)}, site.name, rfq.transaction_date)
    if q.supplier in blocked:
        problems.append("供应商准入受限 · " + blocked[q.supplier])
    comparison = []
    back = returned([b.name for b in bids])
    for bid in bids:
        if not frappe.has_permission(ib.QUOTE, "read", doc=bid.name):
            continue
        prices, amount = ib.basket(rfq.items, items[bid.name])
        comparison.append(dict(name=bid.name, supplier=bid.supplier_name or bid.supplier, prices=prices,
                               total=amount, state=_status(bid.docstatus, bid.name in back, rfq.get(ib.CLOSED),
                                                          award, bid.name), valid_till=bid.valid_till,
                               comparable=bool(bid.supplier not in blocked and bid.docstatus == 1 and amount is not None and bid.valid_till
                                 and getdate(bid.transaction_date) <= today <= getdate(bid.valid_till)
                                 and bid.status not in ("Expired","Stopped","Cancelled"))))
    comparison.sort(key=lambda b: (b["name"] != q.name, b["supplier"]))
    for row in rows:
        row["lowest"] = min((b["prices"][row["id"]] for b in comparison if b["comparable"]
                            and row["id"] in b["prices"]), default=None)
    comparable = {b["name"] for b in comparison if b["comparable"]}
    count = len({b.supplier for b in bids if b.name in comparable})
    reviewer = meal_purchasing._can_review(q.company) and q.has_permission("submit")
    open_rfq = not (award or rfq.get(ib.CLOSED))
    can_review = reviewer and state == "待审核"
    basis = [q.name, str(q.modified), str(rfq.modified), version, state, str(today), rows, problems,
             str(policy.modified) if policy else None,
             [(b["name"],b["state"],b["total"],b["prices"]) for b in comparison]]
    fingerprint = hashlib.sha256(frappe.as_json(basis).encode()).hexdigest()
    return dict(name=q.name, supplier=q.supplier_name or q.supplier, company=q.company, canteen=site.name,
                site=site.canteen_name, inquiry=rfq.name, title=rfq.subject or rfq.name, state=state,
                date=q.transaction_date, valid_till=q.valid_till, deadline=rfq.get(ib.CUTOFF),
                currency=frappe.get_cached_value("Company",q.company,"default_currency"),
                submitted_currency=q.currency, submitted_total=q.grand_total, total=total,
                terms=strip_html(q.terms or "")[:1500], rows=rows, comparison=comparison, history=timeline,
                problems=problems, alerts=sum(bool(r["alerts"]) for r in rows), note=note, version=fingerprint,
                threshold=flt(policy and policy.price_deviation), minimum=int(policy.min_quotations or 0) if policy else 0,
                comparable=count, can_review=can_review, accepts=ib.accepting(rfq),
                can_award=bool(open_rfq and state=="已审核" and not problems and rfq.has_permission("write")
                               and meal_purchasing._can_review(q.company)),
                can_order=bool(state=="已选定" and q.supplier not in blocked and not rfq.get(ib.CLOSED) and frappe.has_permission(ib.PO,"create")),
                export=frappe.has_permission(ib.QUOTE, "export"))


@frappe.whitelist(methods=["GET"])
def detail(name: str):
    return _details(*_pair(name))


@frappe.whitelist(methods=["POST"])
def decide(name: str, version: str, action: str, note: str = "", items=None):
    q, rfq, site = _pair(name, lock=True)
    result = _details(q, rfq, site)
    c.require(result["version"] == version, "报价或审核依据已变化，请刷新后再核对。")
    note = note.strip()
    c.require(len(note) <= 800, "审核意见请控制在 800 字以内。")
    if action == "award":
        c.permission(result["can_award"])
        ib.decide(rfq.name, "award", quotation=q.name)
        _write(q, rfq, "选定供应商", note)
        return q.name
    c.permission(result["can_review"], "当前报价不允许审核，请核对岗位、询价状态和报价版本。")
    selected = frappe.parse_json(items) if items else []
    c.require(isinstance(selected, list) and all(isinstance(i, str) for i in selected)
              and set(selected) <= {r["id"] for r in result["rows"]}, "请选择本次询价中的食材。")
    if action == "note":
        c.require(note, "请先填写审核意见。")
        _write(q, rfq, NOTE, note)
    elif action == "return":
        c.require(note, "退回时请填写需要修改的原因。")
        c.require(len(q.items)==len(rfq.items) and {i.request_for_quotation_item for i in q.items}
                  == {i.name for i in rfq.items}, "原报价与询价行无法一一匹配，请联系采购员重新询价。")
        c.require(result["accepts"], "询价已截止，请先在食材询价中延长截止时间，确保供应商能够重新报送。")
        from tongjianyun.canteen_ops.quote_channels import portal_suppliers
        c.require(q.supplier in portal_suppliers([q.supplier]), "请先为该供应商关联可用的门户账号。")
        _write(q, rfq, RETURN, note, items=selected, valid_till=q.valid_till,
               prices={i.request_for_quotation_item:i.rate for i in q.items}, terms=q.terms)
        rfq.add_comment("Workflow","退回供应商报价 · "+frappe.utils.escape_html(q.name))
    elif action == "approve":
        c.require(not result["problems"], "、".join(result["problems"]))
        c.require(not result["alerts"] or note, "存在异常价格，请填写通过依据。")
        _save(q, submit=True)
        _write(q, rfq, APPROVE, note, items=[i["id"] for i in result["rows"] if i["alerts"]])
        rfq.add_comment("Workflow", "审核供应商报价 · "+frappe.utils.escape_html(q.name))
    else:
        frappe.throw("请选择有效审核操作。")
    return q.name


def revision(q):
    if q.docstatus or q.name not in returned([q.name]):
        return None
    event = frappe.get_all(LOG, filters=dict(quotation=q.name, operation=RETURN),
                           fields=["name", "note", "evidence"], order_by="creation desc", limit_page_length=1)[0]
    return dict(token=event.name, reason=event.note, items=json.loads(event.evidence)["items"])


def resubmit(q, rfq, prices, validity, notes):
    c.require(not q.docstatus and q.company == rfq.company and len(q.items) == len(prices)
              and {i.request_for_quotation_item for i in q.items} == set(prices)
              and all(i.request_for_quotation == rfq.name for i in q.items),
              "报价明细与原询价不一致，请联系园方核对。")
    changes = []
    for line in q.items:
        rate = flt(prices[line.request_for_quotation_item])
        if flt(line.rate) != rate:
            changes.append(dict(title=line.item_name or line.item_code, before=line.rate, after=rate, unit=line.uom))
        line.rate = rate
        line.price_list_rate = rate
        line.discount_percentage = line.discount_amount = 0
    q.valid_till = validity
    q.terms = frappe.utils.escape_html(notes).replace("\n","<br>")
    _save(q)
    _write(q, rfq, SENT, notes, changes=changes, valid_till=validity)
    return q.name


def report(site, name):
    from tongjianyun.canteen_ops import briefing

    briefing.check_access("buy")
    data = detail(name)
    c.permission(data["canteen"] == site.name)
    facts = {"食材行数": len(data["rows"]), "异常价格行": data["alerts"],
             "缺少历史参考行": sum(i["reference"] is None for i in data["rows"]),
             "明细不完整行": sum(bool(i["errors"]) for i in data["rows"]),
             "可比有效报价数": data["comparable"], "需核对事项数": len(data["problems"])}
    for flag in ("零价", "偏离历史价", "超协议限价", "高于指导价", "超最高限价", "执行价不符", "无法核价"):
        facts[flag+"行数"] = sum(flag in i["alerts"] for i in data["rows"])
    return dict(title="供应商报价审核建议", topic="buy", date=str(data["date"]), period=str(data["date"]),
                facts=facts, basis=data["version"])


@frappe.whitelist(methods=["POST"])
def analyze(name: str, canteen: str, version: str):
    from tongjianyun.canteen_ops import flow_assistant as assistant

    site = assistant._scope(canteen)
    summary = report(site, name)
    c.require(version == summary["basis"], "报价依据已变化，请刷新。")
    prompt = ("请按优先级列出报价复核建议。仅依据以下统计，不推测食材或供应商身份，不代替人审批或选商。"
              "无历史价不代表异常。使用中文纯文本，不超过250字。" + json.dumps(summary["facts"], ensure_ascii=False))
    return assistant._launch(site, "buy", {"quotation": name}, summary, assistant._fingerprint(site, summary), prompt)
