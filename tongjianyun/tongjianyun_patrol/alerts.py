"""A single native alarm and rectification chain shared by the kitchen, cockpit and regulator."""

import json
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    alarm_findings as cases,
    alarm_input as incoming,
    directory,
    regional_alarms as existing,
)
from . import access as a, budget, capture, media, rules as r


def emit(task, point, rule, photo, cfg, *, frame=1):
    """Called under a camera lock. Coalesce repeated observations but never reopen a closed case."""
    code = rule["id"]
    when = get_datetime(json.loads(task.media)[frame - 1]["at"])
    if cfg["repeat_minutes"]:
        rows = frappe.get_all(
            a.ALERT,
            filters=dict(
                company=point.company,
                canteen=point.canteen,
                camera=point.name,
                rule_id=code,
                recent=[
                    "between",
                    [
                        when - timedelta(minutes=cfg["repeat_minutes"]),
                        when + timedelta(minutes=cfg["repeat_minutes"]),
                    ],
                ],
            ),
            fields=["name", "alarm", "repeated", "recent"],
            order_by="recent desc",
            limit_page_length=1,
        )
        if rows:
            row = rows[0]
            old = frappe.get_doc(incoming.DT, row.alarm, for_update=True)
            if (
                old.company == point.company
                and old.canteen == point.canteen
                and old.camera == point.name
                and old.alarm_type == rule["title"]
                and old.severity == rule["risk"]
                and cases.state(old, cases.linked(old)) in ("待确认", "待下发", "待整改", "整改中")
            ):
                frappe.db.set_value(
                    a.ALERT,
                    row.name,
                    dict(repeated=(row.repeated or 0) + 1, recent=max(when, get_datetime(row.recent))),
                )
                return old.name
    key = a.key("ai-patrol", task.name, code)
    previous = frappe.db.get_value(a.ALERT, dict(event_key=key), "alarm")
    if previous:
        return previous
    content = incoming.normalized(photo)
    alarm = incoming._save_alarm(
        point, key, a.key(key, incoming._digest(content)), when, rule["title"], rule["risk"], "—", content
    )["id"]
    frappe.get_doc(
        dict(
            doctype=a.ALERT,
            event_key=key,
            company=point.company,
            canteen=point.canteen,
            camera=point.name,
            day=when.date(),
            task=task.name,
            alarm=alarm,
            rule_id=code,
            recent=when,
            repeated=0,
        )
    ).insert(ignore_permissions=True)
    budget.notify(point.company, cfg, rule["risk"], rule["risk"] + " · 新增疑似事件，请前往巡检中心核查")
    return alarm


def _get(site, alarm, right="images", lock=False):
    ctx = a.context(site, right)
    c.permission(isinstance(alarm, str) and 0 < len(alarm) <= 140)
    link = frappe.db.get_value(
        a.ALERT,
        dict(ctx.filters, alarm=alarm),
        ["task", "rule_id", "camera", "repeated", "recent"],
        as_dict=True,
    )
    c.permission(link)
    doc = frappe.get_doc(incoming.DT, alarm, for_update=lock)
    c.permission(doc.company == ctx.co and doc.canteen == site and doc.camera == link.camera)
    finding = cases.linked(doc, lock=lock)
    return ctx, doc, finding, link


def _record(ctx, link):
    c.permission(frappe.db.exists(a.TASK, dict(ctx.filters, name=link.task, camera=link.camera)))
    task = frappe.get_doc(a.TASK, link.task)
    checks = json.loads(task.rules)
    rule = next(x for x in checks if x["id"] == link.rule_id)
    report = json.loads(task.result)
    return (
        task,
        rule,
        [row for batch in report.get("rounds", []) for row in batch if row["id"] == link.rule_id],
    )


@frappe.whitelist(methods=["GET"])
def detail(site, alarm):
    ctx, doc, f, link = _get(site, alarm, None)
    status = cases.state(doc, f)
    result = existing._row(doc, f, dict(title=ctx.co, sites={ctx.id: ctx.title}))
    result.update(
        repeated=link.repeated, recent=str(link.recent)[:19], images=ctx.can["images"], actions=[]
    )
    if not ctx.can["images"]:
        result.pop("owner", None)
        result.pop("finding", None)
        return result
    handle = ctx.can["handle"]
    review = ctx.can["review"] and f and f.assigned_to != frappe.session.user
    task, rule, observations = _record(ctx, link)
    result.update(
        task=task.name,
        observations=observations,
        version=cases.version(doc, f),
        history=json.loads(doc.history or "[]"),
        evidence=bool(f and f.evidence),
        rectification=f.rectification if f else "",
        review_note=f.review_note if f else "",
        can_submit=bool(
            f
            and f.progress == "待整改"
            and f.assigned_to == frappe.session.user
            and frappe.has_permission(c.FINDING, "write", doc=f)
        ),
        actions=(
            ["确认", "误报", "确认并整改"]
            if handle and status == "待确认"
            else ["下发整改"]
            if handle and status == "待下发"
            else ["通过", "退回"]
            if review and status == "待复核"
            else []
        ),
        candidates=cases.candidates(doc) if handle and status in ("待确认", "待下发") else [],
    )
    return result


@frappe.whitelist(methods=["POST"])
def picture(site, alarm, version, kind="抓拍", small=0):
    ctx, doc, f, _ = _get(site, alarm)
    c.require(cases.version(doc, f) == version, cases.STALE)
    content = incoming.picture(doc, kind, f)
    if str(small) == "1":
        import base64

        content = base64.b64encode(media.sanitize(base64.b64decode(content), thumb=True)).decode()
    a.audit(ctx, "查看预警图片", doc.name, kind)
    return content


@frappe.whitelist(methods=["POST"])
def handle(site, alarm, version, action, note="", assignee="", due=""):
    directory._locked()
    ctx, doc, f, _ = _get(site, alarm, "images", True)
    rights = dict(alarm_image=True, alarm_handle=ctx.can["handle"], alarm_review=ctx.can["review"])
    if action == "确认并整改":
        cases.process(doc, rights, version, "确认", note, "", "")
        version = cases.version(doc)
        action = "下发整改"
        note = ""
    status = cases.process(doc, rights, version, action, note, assignee, due)
    a.signal()
    return status


@frappe.whitelist(methods=["POST"])
def submit(site, alarm, version, note, image):
    """Same school finding and checks as the native finding form. No automatic completion."""
    ctx, doc, f, _ = _get(site, alarm, "images", True)
    c.permission(
        f
        and f.progress == "待整改"
        and f.assigned_to == frappe.session.user
        and frappe.has_permission(c.FINDING, "write", doc=f)
    )
    c.require(cases.version(doc, f) == version, cases.STALE)
    try:
        note = r.field(note, 300)
    except ValueError as err:
        frappe.throw(str(err))
    raw = media.sanitize(media.decode(image))
    file = incoming.save_evidence("patrol-fix", raw, c.FINDING, f.name)
    c.require(
        file.is_private and file.attached_to_doctype == c.FINDING and file.attached_to_name == f.name,
        "整改图片绑定失败。",
    )
    f.rectification = note
    f.evidence = file.file_url
    f.save()
    status = cases.submit(f, "提交整改")
    a.signal()
    return status


@frappe.whitelist(methods=["POST"])
def compare(site, alarm, version, consent):
    ctx, doc, f, link = _get(site, alarm, "images")
    c.permission(
        ctx.can["patrol"] and consent == capture.TEST_CONSENT and (ctx.can["handle"] or ctx.can["review"])
    )
    c.require(f and f.evidence and cases.version(doc, f) == version, cases.STALE)
    policy, cfg = a.get_policy(ctx.co, True)
    c.require(policy and policy.enabled, "本校尚未启用云端巡检。")
    _, rule, _ = _record(ctx, link)
    import base64

    imgs = [media.sanitize(base64.b64decode(incoming.picture(doc, kind, f))) for kind in ("抓拍", "整改")]
    event = a.key("compare", doc.name, version)
    old = frappe.db.get_value(a.TASK, dict(event_key=event), "name")
    if old:
        return old
    task = capture.new_task(
        ctx.co, site, "整改对比", policy, [rule], event=event, source=alarm, user=frappe.session.user
    )
    a.audit(ctx, "整改图片对比", doc.name, "仅辅助复核")
    return capture.put(task, imgs, keep=1)


@frappe.whitelist(methods=["POST"])
def resolve(site, task_id, version, rule_id="", note="", frame=1):
    """A human may escalate an ambiguous check. Dismissing requires a reason and is audited."""
    ctx = a.context(site, "handle")
    c.permission(isinstance(task_id, str) and frappe.db.exists(a.TASK, dict(ctx.filters, name=task_id)))
    point = a.valid_point(frappe.db.get_value(a.TASK, task_id, "camera"), True)
    _, cfg = a.get_policy(ctx.co, True)
    task = frappe.get_doc(a.TASK, task_id, for_update=True)
    c.require(
        task.state == "待核查" and str(task.modified) == version and task.kind in r.CAPTURES, cases.STALE
    )
    c.permission(task.company == point.company == ctx.co and task.canteen == point.canteen == site)
    try:
        note = r.field(note, 300)
    except ValueError as err:
        frappe.throw(str(err))
    report = json.loads(task.result)
    if rule_id:
        rule = next((x for x in json.loads(task.rules) if x["id"] == rule_id), None)
        c.require(rule and rule_id not in report.get("alarms", {}), "请核对检查项。")
        pictures = json.loads(task.media)
        c.require(str(frame) in ("1", "2", "3") and int(frame) <= len(pictures), "请核对抓拍证据。")
        photo = media.read(pictures[int(frame) - 1])
        report.setdefault("alarms", {})[rule_id] = emit(task, point, rule, photo, cfg, frame=int(frame))
        report["manual_frame"] = int(frame)
    report["manual"] = dict(at=str(now_datetime())[:19], note=note, by=frappe.session.user)
    task.result = a.encode(report)
    task.state = "已预警" if report.get("alarms") else "人工核查"
    task.note = note
    task.save(ignore_permissions=True)
    a.audit(ctx, "人工核查", task.name, note)
    a.signal()
    return task.state


@frappe.whitelist(methods=["POST"])
def previews(site, alarms):
    """Opt-in preview of a visible screenful. One audit entry, no public or reusable image URLs."""
    import base64

    ctx = a.context(site, "images")
    if isinstance(alarms, str):
        c.require(len(alarms) <= 1600, "请核对预警编号。")
        alarms = frappe.parse_json(alarms)
    try:
        ids = r.strings(alarms, 8)
    except ValueError as err:
        frappe.throw(str(err))
    c.require(ids, "请选择要预览的预警。")
    links = frappe.get_all(
        a.ALERT, filters=dict(ctx.filters, alarm=["in", ids]), fields=["alarm", "camera"]
    )
    c.permission(set(ids) == {x.alarm for x in links})
    result = {}
    for link in links:
        doc = frappe.get_doc(incoming.DT, link.alarm)
        c.permission(doc.company == ctx.co and doc.canteen == site and doc.camera == link.camera)
        try:
            content = incoming.picture(doc, "抓拍")
            image = media.sanitize(base64.b64decode(content), thumb=True)
            result[doc.name] = base64.b64encode(image).decode("ascii")
        except (frappe.DoesNotExistError, frappe.ValidationError):
            frappe.clear_last_message()
    a.audit(ctx, "预览抓拍图片", site, "、".join(ids))
    return result
