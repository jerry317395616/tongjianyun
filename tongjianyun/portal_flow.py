"""Limited Flow summaries for portal users. Inputs and prompts are server-owned."""

import json
from time import time

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c, flow_assistant as shared
from tongjianyun.native_flow import MODEL, PORTAL, RESOURCES, audience


def _identity():
    roles = set(frappe.get_roles())
    c.permission(
        audience(roles) == PORTAL
        and frappe.db.exists(
            "User",
            {
                "name": frappe.session.user,
                "enabled": 1,
                "user_type": "Website User",
            },
        )
    )
    return r.PARENT in roles


def _scope(key, family):
    c.permission(isinstance(key, str) and 0 < len(key) <= 140)
    if family:
        from tongjianyun.tongjianyun_family import access

        return access.family(key)
    from tongjianyun.tongjianyun_supplier import access

    return access.portal(key)


def _summary(key, day):
    family = _identity()
    ctx = _scope(key, family)
    if family:
        from tongjianyun.tongjianyun_family import portal

        data = portal.feed(key, day)
        facts = {"可见公示条数": len(data["items"])}
        if data["menu"]:
            meals = data["menu"]["meals"]
            facts["本周公示餐次"] = len(meals)
            facts["当日公示供餐餐次"] = sum(
                str(m["date"]) == data["date"] and not m["stopped"] for m in meals
            )
        return dict(title="家长监督公示概览", date=data["date"], facts=facts)
    from tongjianyun.tongjianyun_supplier import api

    data = api.overview(key)
    facts = {"可见订单数": len(data["orders"]), "配送批次数": len(data["deliveries"])}
    if "quote" in ctx.rights:
        facts["待报价数"] = data["pending"]
    if "money" in ctx.rights and frappe.has_permission(c.STATEMENT, "read"):
        facts["对账单数"] = len(data["statements"])
        facts["发票数"] = len(data["invoices"])
    return dict(title="供应商协同概览", date=data["today"], facts=facts)


def _check_setup():
    from tongjianyun.flow_tools import explainer

    c.permission(
        all(frappe.has_permission(dt, "read", doc=name) for dt, name in RESOURCES)
    )
    agent = frappe.get_doc("Flow Agent", PORTAL)
    model = frappe.get_doc("Flow Model", MODEL)
    provider = frappe.get_doc("Flow Provider", shared.PROVIDER)
    helper = frappe.db.get_single_value("Flow Settings", "small_model")
    c.require(
        agent.enabled
        and agent.model == MODEL
        and agent.is_system_generated
        and not agent.public
        and agent.instructions == explainer.instructions
        and not agent.tools
        and not agent.skills
        and not agent.knowledge_bases
        and not agent.sub_agents
        and model.enabled
        and not model.embedding
        and model.provider == shared.PROVIDER
        and model.model_id == shared.MODEL_ID
        and not model.base_url
        and provider.enabled
        and (provider.base_url or "").rstrip("/") == "https://api.deepseek.com"
        and helper in (None, "", MODEL),
        "门户助手暂不可用，请联系管理员检查配置。",
    )


def _key(token):
    c.permission(isinstance(token, str) and 1 <= len(token) <= 80)
    return shared._key("portal:" + token)


@frappe.whitelist(methods=["POST"])
def preview(key, day=""):
    c.require(isinstance(day, str) and len(day) <= 10, "请检查日期。")
    snapshot = _summary(key, day or str(getdate()))
    _check_setup()
    token = frappe.generate_hash(length=24)
    frappe.cache.set_value(_key(token), (key, snapshot), expires_in_sec=300)
    return dict(snapshot, token=token)


@frappe.whitelist(methods=["POST"])
def generate(token):
    entry = frappe.cache.get_value(_key(token))
    c.require(entry and len(entry) == 2, "请重新查看汇总。")
    key, snapshot = entry
    c.require(snapshot == _summary(key, snapshot["date"]), "数据已变化，请重新核对。")
    _check_setup()
    shared.check_quota()
    frappe.cache.delete_value(_key(token))

    def start():
        from frappe.flow.lib.session import new_session

        frappe.flags.tjy_portal_flow = True
        try:
            session = new_session(
                PORTAL, model=MODEL, title=snapshot["title"], approval_mode="Ask"
            )
            run = session.chat(
                json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
            )
            return session.name, run.name
        finally:
            frappe.flags.tjy_portal_flow = False

    session, run = shared._flow_call("portal", start)
    frappe.cache.set_value(
        _key(run), (key, snapshot, session, time()), expires_in_sec=900
    )
    return {"run": run}


@frappe.whitelist(methods=["POST"])
def result(run):
    entry = frappe.cache.get_value(_key(run))
    c.permission(entry and len(entry) == 4)
    key, snapshot, session_name, started = entry
    _scope(key, _identity())
    _check_setup()
    session = frappe.get_doc("Flow Session", session_name)
    doc = frappe.get_doc("Flow Run", run)
    c.permission(
        doc.owner == session.owner == frappe.session.user
        and doc.session == session.name
        and session.agent == PORTAL
        and session.model == MODEL
        and session.approval_mode == "Ask"
    )
    if doc.status == "Running":
        shared._flow_call("portal sync", session.sync)
        doc.reload()
    if doc.status == "Completed" and doc.output:
        c.require(
            snapshot == _summary(key, snapshot["date"]), "数据有变化，请重新核对。"
        )
        return {"status": "Completed", "text": doc.output[:1500]}
    if doc.status == "Running":
        if time() - started < shared.TIMEOUT_SECONDS:
            return {"status": "Running"}
        shared._flow_call("portal timeout", session.abort)
    if doc.status == "Paused":
        shared._flow_call("portal cancel", session.cancel_pending)
    return {"status": "Failed"}
