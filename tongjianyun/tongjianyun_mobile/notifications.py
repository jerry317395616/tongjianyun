"""Opt-in, recipient-bound notices. No staff names, student data or source record text leaves the site."""

import json
import re

import frappe
import requests

from tongjianyun.tongjianyun_integrations import directory, dingtalk, matching
from . import access as a, preferences as p, workbench, management

SEND = "https://oapi.dingtalk.com/topapi/message/corpconversation/asyncsend_v2"


def ding_target(ctx):
    if (
        ctx.regional
        or not ctx.policy.get("ding")
        or not frappe.db.table_exists(directory.LINK)
    ):
        return None
    link = directory._row(ctx.co, full=True)
    if (
        not link
        or not link.app_key
        or not link.synced_at
        or not link.snapshot
        or link.active_run
    ):
        return None
    agent = ctx.policy.get("agent_id") or ""
    if not re.fullmatch(r"[1-9][0-9]{0,18}", agent):
        return None
    employees = frappe.get_all(
        "Employee",
        filters=dict(company=ctx.co, user_id=ctx.actor, status="Active"),
        pluck="name",
    )
    if len(employees) != 1:
        return None
    bindings = json.loads(link.bindings or "{}")
    ids = [uid for uid, item in bindings.items() if item["employee"] == employees[0]]
    if len(ids) != 1 or not re.fullmatch(r"[\w.@-]{1,140}", ids[0]):
        return None
    snapshot = json.loads(link.snapshot)
    people, _ = matching.display(snapshot, bindings, matching.roster(ctx.co))
    uid = ids[0]
    if uid not in snapshot.get("people", {}) or not any(
        person.get("bound") == employees[0] and not person.get("review", True)
        for person in people
    ):
        return None
    return link, agent, uid


def eligible(rows, pref):
    return [
        row
        for row in rows
        if row["channel"] in pref["channels"]
        and row["channel"] not in pref["muted"]
        and row["event"] not in pref["seen"]
        and not row.get("waiting")
    ]


def dispatch():
    """Dormant unless a school and its staff member have both subscribed."""
    if not frappe.db.table_exists(p.PROFILE) or not frappe.db.table_exists(p.POLICY):
        return
    active = {
        (r.company, r.canteen)
        for r in frappe.get_all(p.POLICY, fields=["company", "canteen", "config"])
        if json.loads(r.config).get("ding")
    }
    if not active:
        return
    for row in frappe.get_all(
        p.PROFILE, fields=["name", "company", "canteen", "prefs"]
    ):
        if (row.company, row.canteen) in active and json.loads(row.prefs).get("ding"):
            frappe.enqueue(
                "tongjianyun.tongjianyun_mobile.notifications.deliver",
                profile=row.name,
                queue="short",
                job_id="tjy-mobile-" + a.digest(frappe.local.site, row.name)[:24],
                deduplicate=True,
            )


def _send(target, url):
    link, agent, uid = target
    secret = directory._credentials(link)
    if not secret:
        return "配置待核对"
    token = dingtalk._post(
        dingtalk.TOKEN, {"appKey": link.app_key, "appSecret": secret}
    )
    body = dict(
        agent_id=int(agent),
        userid_list=uid,
        to_all_user=False,
        msg=dict(
            msgtype="text",
            text=dict(content="童健云 · 有新的工作事项待核对，登录后查看。\n" + url),
        ),
    )
    response = requests.post(
        SEND,
        params={"access_token": token},
        json=body,
        timeout=(4, 10),
        allow_redirects=False,
    )
    if response.status_code != 200:
        return "渠道待核对"
    data = response.json()
    return (
        "渠道已受理"
        if isinstance(data, dict)
        and data.get("errcode") in (0, "0")
        and data.get("task_id")
        else "渠道未受理"
    )


def deliver(profile):
    """One digest per account, site and day. Claim before I/O to avoid duplicate sends on a timeout."""
    row = frappe.db.get_value(
        p.PROFILE, profile, ["actor", "company", "canteen", "prefs"], as_dict=True
    )
    if (
        not row
        or not json.loads(row.prefs).get("ding")
        or row.actor in ("Administrator", "Guest")
    ):
        return
    if not frappe.db.exists(
        "User", dict(name=row.actor, enabled=1, user_type="System User")
    ):
        return
    previous = frappe.session.user
    try:
        frappe.set_user(row.actor)
        try:
            ctx = a.context(row.company, row.canteen)
            if ctx.now.hour != int(ctx.policy.get("hour", 8)):
                return
            pref = p.present(ctx)
            if not pref["ding"]:
                return
            token = a.digest(
                frappe.local.site, ctx.actor, ctx.co, ctx.id, str(ctx.today), "ding"
            )
            if frappe.db.exists(p.DELIVERY, dict(identifier=token)):
                return
            target = ding_target(ctx)
            if not target:
                return
            events = eligible(workbench.build(ctx)["rows"], pref)
            if not events:
                return
            url = management.origin() + "/mobile_work?tab=tasks"
            if not url.startswith("https://"):
                return
            marker = frappe.get_doc(
                dict(
                    doctype=p.DELIVERY,
                    **ctx.filters,
                    actor=ctx.actor,
                    identifier=token,
                    event_id=a.digest(sorted(e["event"] for e in events))[:24],
                    state="待核对",
                    channel="钉钉",
                    summary="个人待办摘要 · 仅提醒登录查看",
                )
            ).insert(ignore_permissions=True)
            frappe.db.commit()
        except (
            frappe.PermissionError,
            frappe.DoesNotExistError,
            frappe.DuplicateEntryError,
            frappe.ValidationError,
        ):
            frappe.db.rollback()
            return
        try:
            state = _send(target, url)
        except (
            dingtalk.DirectoryError,
            requests.RequestException,
            ValueError,
            TypeError,
        ):
            state = "结果待核对"
        frappe.db.set_value(p.DELIVERY, marker.name, "state", state)
        frappe.db.commit()
    finally:
        frappe.set_user(previous)


def recent(ctx):
    filters = dict(ctx.filters)
    if not ctx.manager:
        filters["actor"] = ctx.actor
    return [
        dict(time=str(row.creation)[:16], state=row.state, channel=row.channel)
        for row in frappe.get_all(
            p.DELIVERY,
            filters=filters,
            fields=["creation", "state", "channel"],
            order_by="creation desc",
            limit_page_length=10,
        )
    ]
