"""One successful request and all of its native records share a transaction."""

import base64
import json
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import frappe
from frappe.utils import get_datetime
from frappe.utils.file_manager import save_file
from tongjianyun.canteen_ops import common as c
from tongjianyun.nutrition_math import mass_in_grams
from tongjianyun.tongjianyun_cockpit.access import DEVICE, READING, text
from tongjianyun.tongjianyun_supervision import alarm_input, directory
from . import access as a


def qty(raw, zero=False):
    try:
        v = Decimal(str(raw))
    except InvalidOperation:
        frappe.throw("请输入有效的数量")
    c.require(
        v.is_finite()
        and (v >= 0 if zero else v > 0)
        and v < 100000000
        and v.as_tuple().exponent >= -6,
        "数量范围或小数位数不正确",
    )
    return v


def attach(doc, image):
    c.require(
        isinstance(image, str) and 0 < len(image) <= 6500000,
        "请上传小于 4.5 MB 的现场照片",
    )
    try:
        raw = base64.b64decode(image, validate=True)
    except ValueError:
        frappe.throw("照片编码无效")
    raw = alarm_input.normalized(raw)
    file = save_file(
        "field-" + frappe.generate_hash(length=20) + ".jpg",
        raw,
        doc.doctype,
        doc.name,
        is_private=1,
    )
    c.permission(
        file.is_private
        and file.attached_to_doctype == doc.doctype
        and file.attached_to_name == doc.name
    )
    return file.file_url


def photo(doc, url):
    c.attached_file(doc, url, required=True, image=True)
    name = frappe.db.get_value(
        "File",
        dict(
            attached_to_doctype=doc.doctype,
            attached_to_name=doc.name,
            is_private=1,
            file_url=url,
        ),
        "name",
    )
    c.permission(name)
    raw = frappe.get_doc("File", name).get_content()
    return base64.b64encode(alarm_input.normalized(raw)).decode()


def log(ctx, key, kind, fingerprint, detail):
    return frappe.get_doc(
        dict(
            doctype=a.DT,
            **ctx.filters,
            request_key=key,
            digest=fingerprint,
            kind=kind,
            work_date=ctx.day,
            actor=ctx.actor,
            record_type=detail.get("type"),
            reference=detail.get("id"),
            payload=json.dumps(detail, ensure_ascii=False, default=str),
        )
    ).insert(ignore_permissions=True)


def run(ctx, kind, data, fn):
    uid = data.get("uid")
    c.require(
        isinstance(uid, str) and re.fullmatch("[A-Za-z0-9_-]{16,72}", uid),
        "请刷新后重试",
    )
    key = a.digest("action", ctx.actor, uid)
    fingerprint = a.digest(data)
    existing = frappe.db.get_value(
        a.DT,
        dict(request_key=key),
        ["digest", "payload"],
        as_dict=True,
        for_update=True,
    )
    if existing:
        c.require(
            existing.digest == fingerprint, "该请求已处理，内容发生变化，请刷新核对"
        )
        return dict(json.loads(existing.payload)["result"], duplicate=True)
    ctx.proofs = []
    result = fn(ctx, kind, data)
    proof = result.pop("_proof", None)
    entry = log(
        ctx,
        key,
        kind,
        fingerprint,
        dict(
            result=result,
            id=result.get("id"),
            type=result.get("type"),
            scales=ctx.proofs,
            proof=proof,
        ),
    )
    if (kind == "count" and data.get("photo")) or result.get(
        "type"
    ) == "Tongjianyun Companion Booking":
        url = attach(entry, data.get("photo"))
        if kind == "count":
            body = json.loads(entry.payload)
            body["proof"] = url
            entry.db_set("payload", json.dumps(body, ensure_ascii=False))
    from .preferences import all_apps
    directory._event(
        "移动作业",
        entry.name,
        all_apps()[kind] + " · " + str(result.get("id") or ""),
        ctx.co,
    )
    return result


def reading_key(name):
    return a.digest("net", name)


def recent(ctx):
    devices = frappe.get_all(
        DEVICE,
        filters=dict(ctx.filters, enabled=1),
        fields=["name", "title", "kind", "last_seen", "payload"],
    )
    result = []
    for d in devices:
        if d.kind not in ("智能电子秤", "智能留样柜"):
            continue
        ttl = json.loads(d.payload).get("ttl", 0)
        result.append(
            dict(
                id=d.name,
                kind=d.kind,
                title=d.title,
                seen=str(d.last_seen or "")[:19],
                online=bool(
                    d.last_seen
                    and ctx.now - get_datetime(d.last_seen) <= timedelta(seconds=ttl)
                ),
            )
        )
    ids = [d.name for d in devices]
    rows = (
        frappe.get_all(
            READING,
            filters=dict(
                ctx.filters, device=["in", ids], kind="智能电子秤", day=ctx.day
            ),
            fields=["name", "title", "observed", "payload"],
            order_by="observed desc",
            limit_page_length=500,
        )
        if ids
        else []
    )
    used = (
        set(
            frappe.get_all(
                a.DT,
                filters={"request_key": ["in", [reading_key(r.name) for r in rows]]},
                pluck="request_key",
            )
        )
        if rows
        else set()
    )
    values = []
    for r in rows:
        raw = json.loads(r.payload)
        actions = {
            "采购": "accept",
            "入库": "in",
            "出库": "out",
            "退库": "return",
            "盘点": "count",
        }
        if actions.get(raw.get("purpose")) not in ctx.actions or not raw.get(
            "reference"
        ):
            continue
        values.append(
            dict(
                key=r.name,
                at=str(r.observed),
                title=r.title,
                ref=raw["reference"],
                purpose=raw["purpose"],
                kg=raw["kg"],
                gross=raw.get("gross_kg"),
                tare=raw.get("tare_kg"),
                used=reading_key(r.name) in used,
            )
        )
    return dict(devices=result, weights=values)


def weigh(ctx, item, action, ref, unit):
    amount = qty(item.get("qty"), action == "盘点")
    if not item.get("reading"):
        return float(amount)
    r = a.checked(ctx, READING, item["reading"], True)
    raw = json.loads(r.payload)
    c.permission(
        r.kind == "智能电子秤"
        and frappe.db.exists(DEVICE, dict(ctx.filters, name=r.device, enabled=1))
    )
    c.require(
        raw.get("purpose") == action
        and raw.get("reference") == ref
        and str(r.day) == str(ctx.day),
        "称重记录与业务日期、用途或明细不匹配",
    )
    c.require(raw.get("stable") or action == "采购", "请等待稳定读数")
    factor = mass_in_grams(unit)
    c.require(factor, "当前单位不能换算为千克")
    net = Decimal(str(raw["kg"])) * 1000 / Decimal(str(factor))
    reason = text(item.get("override", ""), 200)
    c.require(
        abs(net - amount) <= Decimal("0.000001") or reason, "修改电子秤读数时须填写原因"
    )
    key = reading_key(r.name)
    c.require(not frappe.db.exists(a.DT, dict(request_key=key)), "称重记录已使用")
    evidence = dict(
        id=r.name,
        type=READING,
        ref=ref,
        kg=raw["kg"],
        unit=unit,
        qty=str(amount),
        reason=reason,
    )
    log(ctx, key, "weight", key, evidence)
    ctx.proofs.append(evidence)
    return float(amount)
