import frappe
from frappe.utils import cint, get_url_to_form, getdate
from frappe.utils.print_format_generator import get_qr_code

from tongjianyun.canteen_ops import purchasing
from tongjianyun.canteen_ops.common import CANTEEN, DELIVERY, SAMPLE, linked, require, submitted


@frappe.whitelist(methods=["GET"])
def get_labels(doctype, names, food_lots=0):
    require(doctype in (DELIVERY, SAMPLE), "请选择配送批次或食品留样。")
    names = frappe.parse_json(names)
    require(isinstance(names, list) and 0 < len(names) <= 50 and all(isinstance(name, str) for name in names),
            "每次最多打印 50 张标签。")
    if cint(food_lots):
        require(doctype == DELIVERY and len(names) == 1, "请选择一张配送单打印食材标签。")
        doc = linked(DELIVERY, names[0])
        require(doc.docstatus < 2 and doc.progress != "拒接", "该配送单已作废或拒接。")
        doc.onload()
        titles = (doc.get_onload() or {}).get("delivery_item_names", {})
        qr = get_qr_code(f"TGY-MEAL:{doc.qr_token}")
        labels = []
        seen = set()
        for row in doc.items:
            ref = row.receipt_trace_no or row.lot_number
            if not ref or not row.manufactured_on or not row.expires_on:
                continue
            source = row.lot_source or "上游原批号"
            key = (row.item_code, source, ref, str(row.manufactured_on), str(row.expires_on))
            if key in seen:
                continue
            seen.add(key)
            text = [doc.supplier, source, ("到货追溯号 " if row.receipt_trace_no else "供应商批号 ") + ref,
                    f"生产日期 {row.manufactured_on}", f"有效期至 {row.expires_on}"]
            labels.append(dict(title=titles.get(row.item_code) or row.item_code, name=doc.name, qr=qr, text=text))
        require(labels, "请先补齐至少一批食材的批次资料。")
        return labels
    labels = []
    for name in dict.fromkeys(names):
        doc = submitted(linked(doctype, name))
        site = linked(CANTEEN, doc.canteen)
        if doctype == DELIVERY:
            value = f"TGY-MEAL:{doc.qr_token}"
            info = [site.canteen_name, doc.package_reference, str(doc.expected_on), doc.purchase_order]
            title = "随货标签"
        else:
            doc.check_permission("print")
            value = get_url_to_form(SAMPLE, doc.name)
            dish = linked("BOM", doc.dish) if doc.dish else None
            title = (dish.get("item_name") or dish.item) if dish else doc.external_dish
            info = [site.canteen_name, f"{doc.meal_type} · {title}",
                    f"留样 {doc.sampled_at} · {doc.weight} 克", f"保存至 {doc.dispose_after}", doc.storage_location]
            title = "食品留样标签"
        qr = get_qr_code(value)
        require(qr, "无法生成该单据的二维码。")
        labels.append(dict(title=title, name=doc.name, qr=qr, text=info))
    return labels


@frappe.whitelist(methods=["GET"])
def order_site(purchase_order):
    order = linked("Purchase Order", purchase_order)
    return purchasing.order_site(order, strict=False)


@frappe.whitelist(methods=["GET"])
def order_review_status(purchase_order):
    order = linked("Purchase Order", purchase_order)
    if not order.custom_meal_week or order.docstatus != 0:
        return {}
    canteen = purchasing.order_site(order, strict=False)
    if not canteen or not frappe.has_permission(CANTEEN, "read", doc=canteen):
        return {}
    confirmed = (frappe.parse_json(order.custom_meal_quote_snapshot or "{}") or {}).get("confirmed") is True
    applied = bool(order.items and all(row.supplier_quotation for row in order.items))
    step = purchasing.pending_price_review(order, canteen) if confirmed or applied else {}
    blocked, _, warning = purchasing.regional.reasons(purchasing.regional.assessment(order))
    result = {"canteen": canteen, "blocked": blocked, "regional_warning": warning, **step}
    if not step:
        existing = frappe.db.get_value(purchasing.PRICE, {"purchase_order": order.name, "company": order.company,
            "canteen": canteen, "docstatus": ("<", 2)}, "name", order_by="docstatus desc, creation asc")
        if existing:
            result["has_review"] = True
            if frappe.has_permission(purchasing.PRICE, "read", doc=existing):
                result["record"] = existing
    if applied and step.get("draft") and step.get("can_submit") and not confirmed:
        from tongjianyun import meal_purchasing
        draft = linked(purchasing.PRICE, step["draft"])
        if (draft.owner != frappe.session.user and order.owner != frappe.session.user
                and meal_purchasing._can_review(order.company) and order.has_permission("write")
                and draft.quotation_request and not draft.contract and draft.decision_reason
                and not any(r.get("reasons") for r in frappe.parse_json(draft.basis)["rows"])):
            result["combined"] = dict(version=str(draft.modified), reason=draft.decision_reason,
                                      inquiry=draft.quotation_request)
    if step.get("can_create"):
        quotes = {row.supplier_quotation for row in order.items if row.supplier_quotation}
        sources = set(frappe.get_all("Supplier Quotation Item", filters={"parenttype": "Supplier Quotation",
            "parent": ("in", list(quotes)), "request_for_quotation": ("is", "set")}, pluck="request_for_quotation")) if quotes else set()
        if len(sources) == 1:
            source = sources.pop()
            if frappe.has_permission("Request for Quotation", "read", doc=source):
                result["quotation_request"] = source
                if len(quotes) == 1 and applied and frappe.has_permission("Supplier Quotation", "read", doc=next(iter(quotes))):
                    from tongjianyun.canteen_ops import quotation_review as qr
                    offer = next(iter(quotes))
                    if frappe.db.get_value("Request for Quotation", source, qr.ib.AWARD) == offer:
                        note = frappe.db.get_value(qr.LOG, {"quotation":offer, "inquiry":source, "operation":"选定供应商"},
                                                   "note", order_by="creation desc")
                        result["award_reason"] = note or ""
    return result


@frappe.whitelist(methods=["GET"])
def order_delivery_status(purchase_order):
    order = linked("Purchase Order", purchase_order)
    result = {"batches": []}
    if order.docstatus != 1 or not order.get("custom_meal_week"):
        return result
    if frappe.has_permission(DELIVERY, "read"):
        result["batches"] = frappe.get_list(
            DELIVERY, filters={"purchase_order": order.name, "docstatus": ["<", 2]},
            fields=["name", "docstatus", "progress"], order_by="creation desc", limit_page_length=0,
        )
        result["pending"] = next((batch.name for batch in result["batches"]
                                  if batch.docstatus == 0 and batch.progress != "拒接"), None)
    if order.status in purchasing.FINAL_ORDER_STATES or purchasing.restricted_supplier() or not frappe.has_permission(DELIVERY, "create"):
        return result
    if purchasing.order_site(order, strict=False):
        pending, remaining = purchasing.dispatch_balance(
            list(purchasing.remaining_delivery_items(order)), order.schedule_date, purchasing.delivery_drafts(order.name)
        )
        result["pending"] = pending if any(b.name == pending for b in result["batches"]) else None
        result["can_create"] = bool(remaining or result["pending"])
        if remaining and not result.get("pending"):
            result["overdue"] = purchasing.first_delivery_date(remaining, order.schedule_date) < getdate()
        if not result.get("pending") and any(batch.docstatus == 1 for batch in result["batches"]):
            result["remaining"] = [
                {"name": row.name, "quantity": float(qty)} for row, qty in remaining
            ]
    else:
        requests = {row.material_request for row in order.items if row.material_request}
        if len(requests) == 1:
            request = next(iter(requests))
            if frappe.has_permission("Material Request", "read", doc=request):
                result["dispatch_request"] = request
    return result


@frappe.whitelist(methods=["GET"])
def dispatch_source(request):
    from tongjianyun.canteen_ops.common import linked
    linked("Material Request", request)
    for kind in ("Meal Plan Adjustment", "Meal Planning Week"):
        if not frappe.has_permission(kind, "read"):
            continue
        names = frappe.get_list(kind,filters={"material_request":request,"docstatus":1},pluck="name",limit_page_length=1)
        if names:
            doc = linked(kind,names[0])
            return {"week_name":doc.meal_week,"meal_adjustment":doc.name} if kind=="Meal Plan Adjustment" else {"week_name":doc.name}


@frappe.whitelist(methods=["GET"])
def dispatch_overview(name):
    dispatch = linked(purchasing.DISPATCH, name)
    links = {}
    for key, doctype, label_field in (
        ("canteen", CANTEEN, "canteen_name"),
        ("meal_week", purchasing.WEEK, "title"),
        ("meal_adjustment", purchasing.ADJUSTMENT, None),
        ("policy", purchasing.POLICY, "policy_name"),
    ):
        value = dispatch.get(key)
        if not value:
            continue
        allowed = frappe.has_permission(doctype, "read", doc=value)
        label = frappe.db.get_value(doctype, value, label_field) if allowed and label_field else None
        links[key] = dict(title=label or value, readable=bool(allowed))
        if key == "meal_week" and allowed:
            links[key]["period"] = frappe.db.get_value(doctype, value, ["week_start", "week_end"])

    overview = dict(
        links=links,
        assignee=frappe.get_cached_value("User", dispatch.assigned_to, "full_name") if dispatch.assigned_to else None,
        due_passed=bool(dispatch.needed_by and getdate(dispatch.needed_by) < getdate()),
        request=None,
    )
    if not dispatch.material_request or not frappe.has_permission(purchasing.REQUEST, "read", doc=dispatch.material_request):
        return overview
    request = linked(purchasing.REQUEST, dispatch.material_request)
    require(request.company == dispatch.company, "采购申请与下发单须属于同一园所。")
    precision = frappe.get_precision("Material Request Item", "qty")
    overview["request"] = dict(
        row_count=len(request.items),
        item_count=len({row.item_code for row in request.items if row.item_code}),
        order_closed=request.docstatus != 1 or request.status in ("Stopped", "Cancelled") or (request.per_ordered or 0) >= 100,
        preview=[dict(title=row.item_name or row.item_code, quantity=row.qty,
                      unit=row.uom, precision=precision if precision is not None else 3,
                      date=row.schedule_date or request.schedule_date) for row in request.items[:2]],
    )
    if dispatch.docstatus == request.docstatus == 1:
        overview["inquiries"] = [dict(name=row.name, docstatus=row.docstatus)
                                 for row in purchasing.request_quotations(dispatch.company, [request.name])]
    return overview


def _dispatch_source(name):
    dispatch = submitted(linked(purchasing.DISPATCH, name))
    request = submitted(linked(purchasing.REQUEST, dispatch.material_request))
    require(request.company == dispatch.company, "采购申请与下发单须属于同一园所。")
    return request


@frappe.whitelist(methods=["GET"])
def dispatch_quotations(name):
    request = _dispatch_source(name)
    return [{"name": row.name, "docstatus": row.docstatus}
            for row in purchasing.request_quotations(request.company, [request.name])]


@frappe.whitelist(methods=["POST"])
def inquiry_draft(name):
    """Return an unsaved RFQ. School permissions need the actual source rows at create time."""
    from frappe.utils import flt
    from tongjianyun.canteen_ops import inquiry_board, request_progress
    from tongjianyun.canteen_ops.common import permission

    inquiry_board.buyer_access()
    permission(frappe.has_permission(purchasing.RFQ, "create"), "当前账号无权创建食材询价。")
    request = _dispatch_source(name)
    require(request.material_request_type == "Purchase" and request.status not in ("Stopped", "Cancelled")
            and not request.custom_meal_superseded_by, "请从有效的采购申请下发单发起询价。")
    draft = frappe.new_doc(purchasing.RFQ)
    draft.update(dict(company=request.company, schedule_date=request.schedule_date, subject="食堂食材询价",
                      message_for_supplier="请按清单的数量和采购单位报价，并填写有效期、供货条件和预计到货时间。"))
    for row in request_progress._outstanding_rows(request.items).values():
        factor = flt(row.conversion_factor)
        require(factor > 0, "请先核对申请明细的采购单位换算系数。")
        remaining = request_progress._outstanding(row)
        draft.append("items", dict(item_code=row.item_code, item_name=row.item_name, description=row.description,
                     uom=row.uom, stock_uom=row.stock_uom, conversion_factor=factor, stock_qty=remaining,
                     qty=remaining / factor, warehouse=row.warehouse, schedule_date=row.schedule_date,
                     material_request=request.name, material_request_item=row.name, image=row.image,
                     cost_center=row.cost_center, project_name=row.project))
    require(draft.items, "已无待采购的食材，请刷新采购进度。")
    draft.check_permission("create")
    return draft
