"""Daily warning history, no retroactive delivery, in-app notifications only."""

from datetime import timedelta

import frappe
from frappe.utils import getdate
from frappe.utils.data import escape_html
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
    warning_rules as rules,
    warning_sources,
)

FIELDS = "name company record_key canteen kind origin first_seen seen_on due_on severity summary finding_id closed_on modified"
ROUTES = {
    "health": "regional-workforce",
    "person": "regional-workforce",
    "vendor": "regional-vendors",
    "admission": "regional-vendors",
    "expiry": "regional-stock-funds",
    "stock": "regional-stock-funds",
    "safety": "regional-ledgers",
    "ledger": "regional-ledgers",
    "order": "regional-orders",
    "price": "regional-orders",
    "receipt": "regional-receipts",
    "menu": "regional-meal-cost",
    "fund": "regional-meal-balance",
    "settlement": "regional-settlements",
    "alarm": "regional-alarms",
    "device": "regional-video",
    "complaint": "regional-complaints",
    "rectify": "regional-ledgers",
}
SHARED = {"complaint", "safety", "ledger", "alarm", "rectify"}


def records(s, first):
    if not s["kinds"]:
        return {}
    base = dict(company=s["id"], kind=board._inside(s["kinds"]))
    result = {}
    for extra in [{"seen_on": (">=", first)}, {"closed_on": ("is", "not set")}]:
        for r in board._rows(rules.EVENT, dict(base, **extra), FIELDS):
            if (
                r.company == s["id"]
                and r.kind in s["kinds"]
                and (not r.canteen or r.canteen in s["sites"])
            ):
                result[r.record_key] = r
    return result


def combine(s, now, first, docs, policies, live=True):
    saved = records(s, first)
    if not live:
        return saved, [], set()
    current, notes, failed = warning_sources.collect(s, now, docs, policies)
    for key, r in current.items():
        r = dict(r)
        old = saved.get(key)
        if old and old.finding_id and r["kind"] not in SHARED:
            r["finding_id"] = old.finding_id
        saved[key] = frappe._dict(
            r,
            first_seen=str(old.first_seen) if old else str(now),
            seen_on=str(now),
            modified=str(old.modified) if old else "",
            name=old.name if old else "",
            closed_on=None,
        )
    for key, r in saved.items():
        if key not in current and not r.closed_on and r.kind not in failed:
            r.closed_on = str(now)
    return saved, notes, failed


def persist(row):
    previous = frappe.db.get_value(
        rules.EVENT, dict(record_key=row.record_key), "name", for_update=True
    )
    doc = (
        frappe.get_doc(rules.EVENT, previous, for_update=True)
        if previous
        else frappe.new_doc(rules.EVENT)
    )
    c.require(
        not previous
        or (
            doc.company == row.company
            and (doc.canteen or "") == (row.canteen or "")
            and doc.kind == row.kind
        ),
        "预警来源已变化。",
    )
    doc.update({k: row.get(k) for k in FIELDS.split() if k not in ("modified", "name")})
    doc.save(ignore_permissions=True)
    return doc


def links(s, rows):
    lookup = {r.origin: r for r in rows.values() if r.kind in ("ledger", "safety")}
    ids = {r.finding_id for r in rows.values() if r.finding_id}
    base = dict(company=s["id"], docstatus=("<", 2))
    linked = {}
    for field, values in [("name", ids), ("finding_key", {"TJL-" + v for v in lookup})]:
        if not values:
            continue
        for f in board._rows(
            c.FINDING,
            dict(base, **{field: board._inside(values)}),
            "name company canteen progress due_date modified finding_key",
        ):
            if f.company != s["id"] or f.canteen not in s["sites"]:
                continue
            if (f.finding_key or "").startswith("TJL-"):
                r = lookup.get(f.finding_key[4:])
                if r and f.canteen == r.canteen:
                    r.finding_id = f.name
            linked[f.name] = f
    return linked


def phases(row, cfg, now, previous):
    """Never catch up missed stages in bulk. Escalation is independent of local repeats."""
    age = (now - getdate(row.first_seen)).days
    remaining = (getdate(row.due_on) - now).days
    sent = {r.stage for r in previous if r.outcome == "已发送"}
    result = []
    if "首次" not in sent:
        result.append("首次")
    elif (
        cfg["second"] >= 0
        and remaining <= cfg["second"]
        and "二次" not in sent
        and age > 0
    ):
        result.append("二次")
    elif cfg["repeat"]:
        last = max(
            (
                getdate(r.sent_on)
                for r in previous
                if r.stage != "升级" and r.outcome == "已发送"
            ),
            default=now,
        )
        if (now - last).days >= cfg["repeat"]:
            result.append("重复")
    if cfg["escalate"] and age >= cfg["escalate"] and "升级" not in sent:
        result.append("升级")
    return result


def recipients(s, site, cfg, people):
    targets = set()
    managers = {
        p.manager for k, p in s["info"].items() if (not site or k == site) and p.manager
    }
    for token, u in people.items():
        if u["sites"] and (not site or site not in u["sites"]):
            continue
        if (
            token in cfg["users"]
            or set(cfg["roles"]).intersection(u["roles"])
            or (cfg["manager"] and u["id"] in managers)
        ):
            targets.add(u["id"])
    return targets


def _dispatch(row, stage, user, now):
    key = rules.digest(row.record_key, str(now), user or "")
    if frappe.db.exists(rules.LOG, dict(record_key=key)):
        return
    result = "无有效接收人"
    ref = ""
    if user:
        if "Alert" not in frappe.get_hooks("notification_skip_email_types"):
            result = "站内信渠道待核对"
        else:
            text = f"{rules.KINDS[row.kind][0]} · {stage}提醒 · {row.due_on} · {row.record_key[:8]}"
            subject = escape_html(f"{row.company} · {text}，请核对相关业务。")
            event = frappe.get_doc(
                dict(
                    doctype="Notification Log",
                    type="Alert",
                    subject=subject,
                    for_user=user,
                    app="tongjianyun",
                )
            )
            event.insert(ignore_permissions=True)
            ref = event.name
            result = "已发送"
    frappe.get_doc(
        dict(
            doctype=rules.LOG,
            record_key=key,
            company=row.company,
            canteen=row.canteen,
            event_id=row.record_key,
            kind=row.kind,
            stage=stage,
            receiver=user or "",
            sent_on=now,
            notification=ref,
            outcome=result,
        )
    ).insert(ignore_permissions=True)


def scan(s, now):
    co = s["id"]
    frappe.db.get_value("Company", co, "name", for_update=True)
    docs = rules.load([co])
    rows, notes, failed = combine(
        s, now, now - timedelta(days=365), docs, rules.policies(s, now)
    )
    tasks = links(s, rows)
    people = None
    supervisors = {}
    for row in rows.values():
        if row.kind in failed and str(row.seen_on) != str(now):
            continue
        if row.closed_on:
            if str(row.closed_on) == str(now):
                persist(row)
            continue
        if str(row.seen_on) != str(now):
            continue
        persist(row)
        rule = docs.get((co, row.kind))
        task = tasks.get(row.finding_id)
        if not rule or rule.mode != "自定义" or (task and task.progress == "已销项"):
            continue
        # Do not send any backlog that pre-dates a manual activation.
        if getdate(row.due_on) < getdate(rule.effective_on):
            continue
        cfg = rules.config(rule)
        previous = board._rows(
            rules.LOG,
            dict(
                company=co, event_id=row.record_key, sent_on=(">=", rule.effective_on)
            ),
            "stage outcome sent_on",
        )
        schedule = frappe._dict(
            row, first_seen=max(getdate(row.first_seen), getdate(rule.effective_on))
        )
        for stage in phases(schedule, cfg, now, previous):
            if stage == "升级":
                if row.kind not in supervisors:
                    supervisors[row.kind] = rules.supervisors(co, row.kind)
                targets = supervisors[row.kind]
            else:
                if people is None:
                    people = rules.staff(co)
                targets = recipients(s, row.canteen, cfg, people)
            for user in sorted(targets) or [None]:
                _dispatch(row, stage, user, now)
    return notes


def daily(now):
    # The existing daily scheduler runs under Administrator. Never expose this as a public RPC.
    c.permission(frappe.session.user == "Administrator")
    schools = rules.schools()
    rules.attach(schools)
    for s in schools.values():
        frappe.db.savepoint("tjy_warning_daily")
        try:
            scan(s, now)
        except Exception:
            frappe.db.rollback(save_point="tjy_warning_daily")
            frappe.log_error(
                title="预警核对失败 · " + s["id"][:80], message=frappe.get_traceback()
            )


def status(r, task):
    if task and task.canteen == r.canteen:
        return task.progress
    return "已恢复" if r.closed_on else "待核对"


def version(r, task):
    return rules.digest(
        r.record_key,
        r.modified,
        r.summary,
        r.finding_id,
        str(r.closed_on or ""),
        str(task.modified) if task else "",
    )


def messages(s, q):
    """Legacy reminders must match the active school's source, recipient logs alone confer no scope."""
    if "warn_people" not in s["rights"]:
        return []
    result = []
    if s["kinds"]:
        for row in board._rows(
            rules.LOG,
            dict(
                company=s["id"],
                sent_on=("between", [q.start, q.end]),
                kind=board._inside(s["kinds"]),
            ),
            "canteen kind stage receiver sent_on outcome notification event_id",
        ):
            if row.kind in s["kinds"] and (
                not row.canteen or row.canteen in s["sites"]
            ):
                result.append(
                    dict(
                        date=str(row.sent_on),
                        kind=row.kind,
                        site=row.canteen or "",
                        receiver=row.receiver,
                        stage=row.stage,
                        outcome=row.outcome,
                        notification=row.notification,
                        ref=row.event_id[:8],
                    )
                )
    for dt, prefix in ((c.CREDENTIAL, "证照"), (c.LOT_MOVEMENT, "食材批次")):
        if not s["sites"] or not rules.LEGACY.intersection(s["kinds"]):
            continue
        logs = board._rows(
            "Notification Log",
            dict(
                document_type=dt,
                type="Alert",
                subject=("like", prefix + "%"),
                creation=("between", [str(q.start), str(q.end) + " 23:59:59.999999"]),
            ),
            "name creation document_name for_user subject",
        )
        if not logs:
            continue
        refs = {
            r.name: r
            for r in board._rows(
                dt,
                dict(
                    company=s["id"],
                    canteen=board._inside(s["sites"]),
                    name=board._inside(
                        {x.document_name for x in logs if x.document_name}
                    ),
                ),
                "name canteen" + (" subject_kind" if dt == c.CREDENTIAL else ""),
            )
        }
        for log in logs:
            r = refs.get(log.document_name)
            if not r or not log.subject.startswith(
                ("证照临期 · ", "证照已到期 · ", "食材批次临期 · ", "食材批次已过期 · ")
            ):
                continue
            kind = rules.credential(r) if dt == c.CREDENTIAL else "expiry"
            if kind in s["kinds"]:
                result.append(
                    dict(
                        date=str(log.creation)[:16],
                        kind=kind,
                        site=r.canteen,
                        receiver=log.for_user,
                        stage="原有提醒",
                        outcome="已发送",
                        notification=log.name,
                        ref=r.name,
                    )
                )
    ids = {r["notification"] for r in result if r["notification"]}
    reads = (
        {
            r.name: r.for_user
            for r in board._rows(
                "Notification Log",
                dict(name=board._inside(ids), read=1),
                "name for_user",
            )
        }
        if ids
        else {}
    )
    for r in result:
        r["read"] = bool(
            r["notification"] and reads.get(r["notification"]) == r["receiver"]
        )
    return result
