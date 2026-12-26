"""Read-only assistance. Reuse Flow, the school's patrol budget and optional local OCR."""

from functools import lru_cache
from importlib.util import find_spec
import re

import frappe

from tongjianyun.canteen_ops import common as c, briefing, flow_assistant as flow
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_patrol import (
    access as patrol,
    api as inspection,
    capture,
    provider,
)
from . import access as a, scanning

TOPICS = {
    "today": "",
    "issues": "warnings",
    "readiness": "progress",
    "week": "progress",
    "stock": "inventory",
    "kitchen": "kitchen",
    "safety": "sample",
    "menu": "today_menu",
    "delivery": "accept",
    "buy": "request",
    "accounts": "funds",
    "school": "classes",
}
NUMBER = re.compile(
    r"(?<!\d)(\d+(?:[.．]\d{1,4})?)\s*(公斤|千克|斤|克|[Kk][Gg]|[Gg]|包|袋|箱|份|个|元|℃|°C)(?![A-Za-z])"
)
DATE = re.compile(r"(?<!\d)(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?(?!\d)")


def _topics(ctx):
    if not flow._staff():
        return {}
    allowed = {**ctx.actions, **ctx.features}
    return {
        k: title
        for k, title in briefing.options().items()
        if k in TOPICS
        and (not TOPICS[k] or TOPICS[k] in allowed)
        and all("DocType:" + dt not in ctx.denied for dt in briefing.TOPICS[k][1])
    }


def _vision(ctx):
    if not ctx.policy.get("vision") or "alarms" not in ctx.features:
        return False
    scope = patrol.context(ctx.id)
    policy, cfg = patrol.get_policy(ctx.co)
    return bool(
        scope.co == ctx.co
        and scope.can["patrol"]
        and scope.can["images"]
        and (scope.can["manage"] or (scope.local and policy and policy.enabled))
        and any(item["enabled"] for item in cfg["rules"])
        and provider.ready()
    )


def options(ctx):
    return dict(
        topics=_topics(ctx),
        speech=bool(ctx.policy.get("speech")),
        vision=_vision(ctx),
        ocr=bool(find_spec("rapidocr") and find_spec("onnxruntime")),
        consent=capture.TEST_CONSENT,
    )


@lru_cache(maxsize=1)
def _recognizer():
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            "EngineConfig.onnxruntime.intra_op_num_threads": 1,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
    )


def extract(lines):
    """Return candidates with their original text. Never infer units, dates, amounts or people."""
    values = []
    for source in lines:
        for hit in NUMBER.finditer(source):
            values.append(
                dict(value=hit[1].replace("．", "."), unit=hit[2], source=source)
            )
    return dict(
        lines=lines,
        values=values[:50],
        dates=list(
            dict.fromkeys(
                "-".join((y, m.zfill(2), d.zfill(2)))
                for line in lines
                for y, m, d in DATE.findall(line)
            )
        ),
    )


@frappe.whitelist(methods=["POST"])
def recognize(company, canteen, photo):
    ctx = a.context(company, canteen)
    a.require_feature(ctx, "assistant")
    content = scanning.frame(photo)
    gate = "tjy-mobile-ocr:" + a.scoped_user()
    if not frappe.cache.set(gate, "1", ex=4, nx=True):
        frappe.throw("请稍候几秒，再识别下一张。")
    try:
        result = _recognizer()(content)
    except (ImportError, RuntimeError, ValueError, OSError, TypeError):
        frappe.throw("本地识别暂不可用，请换清晰照片或手动录入。")
    rows = [
        str(line).strip()[:200] for line in (result.txts or ()) if str(line).strip()
    ][:150]
    c.require(rows, "未识别到文字，请正对单据重拍。")
    return extract(rows)


@frappe.whitelist(methods=["POST"])
def analyze(
    company, canteen, action, day="", topic="today", question="", fingerprint="", run=""
):
    ctx = a.context(company, canteen, day=day)
    a.require_feature(ctx, "assistant")
    topics = _topics(ctx)
    if action == "result":
        token = text(run, 140, True)
        scope = frappe.cache.get_value(flow._key("run:" + token))
        c.permission(scope and scope[0] == ctx.id and scope[1] in topics)
        return flow.result(token)
    c.permission(isinstance(topic, str) and topic in topics)
    if action == "preview":
        question = text(question, 180)
        if question:
            topic, resolved = briefing.resolve(topic, str(ctx.day), question)
            c.permission(topic in topics, "本岗位暂不支持这类解读。")
        else:
            resolved = ctx.day
        info = flow.preview(ctx.id, topic, str(resolved))
        return {
            k: info[k]
            for k in (
                "topic",
                "title",
                "period",
                "date",
                "lines",
                "note",
                "fingerprint",
                "available",
            )
        }
    c.permission(action == "generate")
    return flow.generate(ctx.id, topic, str(ctx.day), text(fingerprint, 160, True))


@frappe.whitelist(methods=["POST"])
def inspect_photo(company, canteen, photo="", consent="", task=""):
    ctx = a.context(company, canteen)
    a.require_feature(ctx, "assistant")
    if task:
        c.permission("alarms" in ctx.features and ctx.policy.get("vision"))
        task = text(task, 140, True)
        c.permission(
            frappe.db.exists(
                patrol.TASK,
                dict(ctx.filters, name=task, kind="图片测试", request_user=ctx.actor),
            )
        )
        info = inspection.detail(ctx.id, task)
        titles = {x["id"]: x["title"] for x in info["checks"]}
        rows = (info["result"].get("rounds") or [[]])[-1]
        return dict(
            state=info["state"],
            note=info.get("note"),
            rows=[
                dict(
                    title=titles.get(r["id"], "检查项"),
                    detail=r["reason"],
                    info=r["advice"],
                    state=r["status"],
                )
                for r in rows
            ],
        )
    c.permission(_vision(ctx) and consent == capture.TEST_CONSENT)
    raw = text(photo, 3000000, True).split(",", 1)[-1]
    return dict(task=capture.test_image(ctx.id, [raw], consent))
