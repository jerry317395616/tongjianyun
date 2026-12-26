"""Independent, conservative cost accounting. Reservations are committed before model I/O."""

from decimal import Decimal
import json
import re
import time

import frappe
from frappe.utils import now_datetime, getdate, get_system_timezone
from tongjianyun.tongjianyun_patrol import provider, rules as pricing

from . import access as a, rules as r, vision as v

HOLD = "预占"
CHECK = "待核对"
BUSY = "分析中"
ARCHIVE = "用量留存"
FAIL = "分析失败"


def totals(ctx, now, locked=False):
    today = now.date()
    sql = """select billed_on,accounted, sum(amount) as fee, count(*) as calls
        from `tabTjy Visual Event` where company=%s and canteen=%s and billed_on between %s and %s
        group by billed_on,accounted"""
    rows = frappe.db.sql(
        sql + (" for update" if locked else ""), (ctx.co, ctx.id, today.replace(day=1), today), as_dict=True
    )
    out = dict(daily=0, monthly=0, calls=0, held=0, unknown=0)
    for x in rows:
        n = int(x.fee or 0)
        out["monthly"] += n
        if x.accounted == HOLD:
            out["held"] += n
        if x.accounted == CHECK:
            out["unknown"] += n
        if getdate(x.billed_on) == today:
            out["daily"] += n
            out["calls"] += x.calls
    return out


def available(cfg, stats, estimate):
    return all(stats[k] + estimate <= cfg[k] * pricing.UNIT for k in ("daily", "monthly"))


def estimate(prompt, images):
    return pricing.reserve(v.SYSTEM + prompt, images, v.LIMIT)


def existing(ctx, request_id):
    return frappe.db.get_value(
        a.EVENT,
        {**ctx.filters, "request_id": request_id},
        ["name", "state", "scene", "result", "accounted", "amount"],
        as_dict=True,
        for_update=True,
    )


def reserve(ctx, cfg, request_id, scene, now, prompt, images, **metadata):
    # Called under the same canteen lock as settings, retries and all other reservations.
    amount = estimate(prompt, len(images))
    a.c.require(available(cfg, totals(ctx, now, True), amount), "本次预计超出视觉核验预算，已暂停调用。")
    doc = frappe.get_doc(
        dict(
            doctype=a.EVENT,
            **ctx.filters,
            request_id=request_id,
            scene=scene,
            day=metadata["captured"].date(),
            billed_on=now.date(),
            price_peak=int(pricing.peak(now, get_system_timezone())),
            state=BUSY,
            accounted=HOLD,
            amount=amount,
            **metadata,
        )
    )
    doc.insert(ignore_permissions=True)
    return doc


def run(secret, prompt, images, kind, candidates=0):
    """No escaping provider exceptions with credentials, images or model completion text."""
    start = time.monotonic()
    metrics = answer = None
    error = ""
    try:
        metrics, raw = provider.send(prompt, v.LIMIT, images, secret, system=v.SYSTEM)
        answer = r.answer(raw, kind, candidates)
    except provider.Unavailable as ex:
        error = str(ex)
    except Exception:
        error = "返回值不符合核验格式。" if metrics else "服务未返回可核对结果。"
    return metrics, answer, error, int((time.monotonic() - start) * 1000)


def charge(event, metrics, elapsed):
    event.elapsed = elapsed
    if metrics:
        event.tokens_in, event.cached, event.tokens_out = metrics
        event.amount = pricing.cost(*metrics, event.price_peak)
        event.accounted = "已计量"
    else:
        # A timeout does not establish zero spend. Keep the hold until reconciliation.
        event.accounted = CHECK


def trial_result(row):
    data = json.loads(row.result or "{}")
    return dict(
        name=row.name,
        state=row.state,
        accounted=row.accounted,
        fee=pricing.yuan(row.amount),
        note=data.get("note", ""),
        expected=data.get("expected"),
        observed=data.get("observed"),
        kind=data.get("kind"),
    )


@frappe.whitelist(methods=["POST"])
def trial(site, kind, nonce, confirm=""):
    ctx = a.context(site, "usage")
    a.c.require(
        kind in (r.MEAL, r.STAFF) and isinstance(nonce, str) and re.fullmatch("[a-f0-9]{16,64}", nonce),
        "请选择合成测试场景。",
    )
    a.c.require(confirm == "仅发送合成图形并计入用量", "请确认合成图形会产生接口费用。")
    _, cfg = a.policy(ctx, True)
    now = now_datetime()
    key = a.key(ctx.co, ctx.id, r.TRIAL, kind, nonce)
    old = existing(ctx, key)
    if old:
        return trial_result(old)
    calls = frappe.db.sql(
        """select count(*) from `tabTjy Visual Event`
        where company=%s and canteen=%s and billed_on=%s and scene=%s for update""",
        (ctx.co, ctx.id, now.date(), r.TRIAL),
    )[0][0]
    a.c.require(calls < 10, "每食堂每天最多发起 10 次合成验证。")
    a.c.require(provider.ready(), "请在 Flow 中配置可用的 DeepSeek 服务。")
    secret = provider.credential()
    prompt, images, expected = v.artificial(kind)
    doc = reserve(ctx, cfg, key, r.TRIAL, now, prompt, images, captured=now, result=a.encode(dict(kind=kind)))
    name = doc.name
    a.audit(ctx, "发起合成验证", name, kind)
    frappe.db.commit()
    metrics, answer, error, elapsed = run(secret, prompt, images, kind, 3)
    del secret, images
    row = frappe.get_doc(a.EVENT, name, for_update=True)
    if row.accounted != HOLD:
        return trial_result(row)
    charge(row, metrics, elapsed)
    observed = answer.get("count" if kind == r.MEAL else "index") if answer else None
    row.state = FAIL if error else "合成通过" if observed == expected else "合成不符"
    row.result = a.encode(dict(kind=kind, note=error, expected=expected, observed=observed))
    row.save(ignore_permissions=True)
    return trial_result(row)


@frappe.whitelist(methods=["POST"])
def reconcile(site, event, amount, note):
    ctx = a.context(site, "usage")
    a.c.require(
        isinstance(amount, str) and re.fullmatch(r"\d{1,2}(?:\.\d{1,8})?", amount),
        "请填写账单金额，最多 8 位小数。",
    )
    a.policy(ctx, True)
    a.c.permission(isinstance(event, str) and frappe.db.exists(a.EVENT, {**ctx.filters, "name": event}))
    row = frappe.get_doc(a.EVENT, event, for_update=True)
    a.c.require(row.accounted == CHECK, "仅支持核对未返回用量的调用。")
    fee = int(Decimal(amount) * pricing.UNIT)
    a.c.require(0 <= fee <= 10 * pricing.UNIT, "单次用量金额应在 0 到 10 元之间。")
    reason = a.guard(r.text, note, 80)
    a.audit(ctx, "核对用量", row.name, f"{row.amount} → {fee} · {reason}")
    row.update(dict(accounted="人工核对", amount=fee))
    row.save(ignore_permissions=True)
    return dict(fee=pricing.yuan(fee))


def usage(ctx, first, last):
    _, cfg = a.policy(ctx)
    info = totals(ctx, now_datetime())
    for k in ("daily", "monthly", "held", "unknown"):
        info[k] = pricing.yuan(info[k])
    info.update(
        limits={k: cfg[k] for k in ("daily", "monthly")}, model=pricing.MODEL, provider=provider.ready()
    )
    rows = frappe.get_all(
        a.EVENT,
        filters=dict(**ctx.filters, billed_on=["between", [first, last]]),
        fields="name billed_on captured scene state tokens_in cached tokens_out amount price_peak accounted elapsed result".split(),
        order_by="creation desc,name desc",
    )
    for row in rows:
        row.fee = pricing.yuan(row.pop("amount"))
        data = json.loads(row.pop("result") or "{}")
        row.note = data.get("note", "")
        if row.scene == r.TRIAL:
            row.kind = data.get("kind", "")
            row.expected = data.get("expected")
            row.observed = data.get("observed")
    return dict(rows=rows, usage=info)
