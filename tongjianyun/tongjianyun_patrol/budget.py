"""School-wide budget ledger. Reserve under lock before the HTTP call, settle once afterwards."""

import json

import frappe
from frappe.utils import now_datetime
from tongjianyun.canteen_ops import common as c

from . import access as a, rules as r


def totals(co, now=None, *, lock=False):
    day = (now or now_datetime()).date()
    # The caller holds the policy row lock during check + insert. Aggregate on one index range.
    rows = frappe.db.sql(
        """select day, state, sum(amount) amount, count(*) calls, sum(tokens_in) inp, sum(tokens_out) outp
        from `tabTjy Patrol Usage` where company=%s and day between %s and %s group by day,state"""
        + (" FOR UPDATE" if lock else ""),
        (co, day.replace(day=1), day),
        as_dict=True,
    )
    day_amount = month_amount = calls = pending = unknown = inp = out = 0
    for row in rows:
        total = int(row.amount)
        month_amount += total
        if row.state == "预占":
            pending += total
        if row.state == "待核对":
            unknown += total
        if str(row.day) == str(day):
            day_amount += total
            calls += row.calls
            inp += int(row.inp or 0)
            out += int(row.outp or 0)
    return dict(
        daily=day_amount,
        monthly=month_amount,
        calls=calls,
        pending=pending,
        unknown=unknown,
        tokens_in=inp,
        tokens_out=out,
    )


def preflight(co, now):
    # Share a short-lived polling read between cameras. Reservation never reads this cache.
    key = "tjy-patrol-budget:" + a.key(co, now.date())
    stats = frappe.cache.get_value(key)
    if stats is None:
        stats = totals(co, now)
        frappe.cache.set_value(key, stats, expires_in_sec=5)
    return stats


def camera_estimate(checks):
    from . import provider

    text, limit = provider.plan("定时", checks)
    return provider.request_keycost(text, limit, 1)


def affordable(cfg, stats, checks):
    """Cheap preflight only. The authoritative reservation still locks the ledger in the worker."""
    if not checks:
        return False
    amount = camera_estimate(checks)
    return all(stats[k] + amount <= cfg[k] * r.UNIT for k in ("daily", "monthly"))


def summary(co, cfg):
    stats = totals(co)
    for k in ("daily", "monthly", "pending", "unknown"):
        stats[k] = r.yuan(stats[k])
    stats.update(limits={k: cfg[k] for k in ("daily", "monthly")})
    return stats


def notify(co, cfg, category, subject):
    """Opt-in Desk notifications only. No external SMS, webhook, image or identity."""
    if category not in cfg["notify"] or not cfg["alert_users"]:
        return
    if "Alert" not in frappe.get_hooks("notification_skip_email_types"):
        return
    # Failure to deliver a secondary reminder must never roll back evidence or duplicate a paid call.
    frappe.db.savepoint("patrol_reminder")
    try:
        recipients = {person["id"] for person in a.recipients(co)}
        for user in cfg["alert_users"]:
            if user in recipients:
                frappe.get_doc(
                    dict(
                        doctype="Notification Log",
                        for_user=user,
                        type="Alert",
                        app="tongjianyun",
                        subject="智能巡检 · " + subject,
                        from_user="Administrator",
                        link="/desk/ai-patrol",
                    )
                ).insert(ignore_permissions=True)
    except Exception:
        frappe.db.rollback(save_point="patrol_reminder")
        frappe.logger("tjy_patrol").error("Desk notification failed for %s", a.key(co)[:12])


def check_budget(doc, cfg, extra, now):
    stats = totals(doc.company, now, lock=True)
    notices = json.loads(doc.notices or "{}")
    result = ""
    updated = False
    for k, name, period in [("daily", "今日", str(now.date())), ("monthly", "本月", str(now.date())[:7])]:
        ceiling = cfg[k] * r.UNIT
        used = stats[k]
        threshold = 100 if used + extra > ceiling else 80 if used >= ceiling * 8 // 10 else 0
        if used + extra > ceiling:
            result = f"本次预计费用超出{name}剩余预算，已暂停。"
        prev_period, prev_value = notices.get(k) or ["", 0]
        if threshold and (prev_period != period or prev_value < threshold):
            notify(
                doc.company,
                cfg,
                "预算",
                name + ("预算不足，巡检调用暂停" if threshold == 100 else "巡检用量已达预算的 80%"),
            )
            notices[k] = [period, threshold]
            updated = True
    if updated:
        doc.db_set("notices", a.encode(notices), update_modified=False)
    return result


def reserve(task, doc, cfg, estimate, now):
    reason = check_budget(doc, cfg, estimate, now)
    if reason:
        return None, reason
    rec = frappe.get_doc(
        dict(
            doctype=a.USAGE,
            event_key=a.key(task.name, task.stage),
            task=task.name,
            company=task.company,
            canteen=task.canteen,
            day=now.date(),
            state="预占",
            kind=task.kind,
            peak=int(
                r.peak(
                    now, frappe.utils.get_system_timezone(), frappe.conf.get("tjy_patrol_holidays") or []
                )
            ),
            started_at=now,
            amount=estimate,
        )
    )
    return rec.insert(ignore_permissions=True), ""


def settle(record, metrics, ms, reason):
    if record.state != "预占":
        return
    record.duration_ms = ms
    if metrics:
        record.tokens_in, record.tokens_cached, record.tokens_out = metrics
        record.amount = r.cost(*metrics, record.peak)
        record.state = "已计量"
    elif reason.startswith(
        ("DeepSeek 400", "DeepSeek 401", "DeepSeek 402", "DeepSeek 403", "DeepSeek 429")
    ):
        record.amount = 0
        record.state = "未受理"
    else:
        record.state = "待核对"
    record.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def reconcile(site, record, amount, proof):
    ctx = a.context(site, "manage")
    c.permission(isinstance(record, str) and frappe.db.exists(a.USAGE, dict(name=record, company=ctx.co)))
    a.get_policy(ctx.co, True)
    row = frappe.get_doc(a.USAGE, record, for_update=True)
    c.require(row.company == ctx.co and row.state == "待核对", "该笔用量已处理。")
    from decimal import Decimal
    import re

    c.require(
        re.fullmatch(r"\d{1,2}(?:\.\d{1,8})?", str(amount)) and Decimal(str(amount)) <= 20,
        "请填入实际扣费金额。",
    )
    try:
        proof = r.field(proof, 100)
    except ValueError as err:
        frappe.throw(str(err))
    row.amount = int(Decimal(str(amount)) * r.UNIT)
    row.state = "已核对"
    row.save(ignore_permissions=True)
    a.audit(ctx, "核对账单", row.name, f"实际 {amount} 元 · {proof}")
    return True
