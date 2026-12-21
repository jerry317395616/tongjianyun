"""Companion reservation actions. A booking has no evidentiary value by itself."""

import base64
import secrets
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import companion_calendar as cal, directory

_EVALUATION = ContextVar("tjy_booked_companion", default=None)
MAX_MEDIA = 24 * 1024 * 1024


@frappe.whitelist(methods=["GET"])
def overview(mode, day=None):
    actor = cal.scope(mode)
    day = cal.parse_day(day)
    first = day - timedelta(days=day.weekday())
    last = first + timedelta(days=6)
    return cal.project(actor, cal.build(actor, first, last), first, last)


def _input(data):
    item = directory._object(data)
    for field in ("mode", "site", "day", "meal"):
        require(isinstance(item.get(field), str) and item[field], "请选择陪餐学校、日期和餐次。")
    require(item["meal"] in cal.SLOTS, "餐次无效。")
    return item, (item["site"], cal.parse_day(item["day"]), item["meal"])


def _context(item, anchor, write=False):
    site, day, _ = anchor
    actor = cal.scope(item["mode"], site)
    co = actor.sites[site].company
    if write:
        c.lock_company(co)
        permission(frappe.db.get_value("User", actor.user, "enabled", for_update=True))
    # Resolve legacy week owners against all accessible sites before restricting results.
    data = cal.build(actor, day, day)
    return actor, co, data


def _quota(anchor):
    k = cal.key("quota", *anchor)
    existing = frappe.db.get_value(cal.QUOTA, k, "name", for_update=True)
    return frappe.get_doc(cal.QUOTA, k, for_update=True) if existing else None


def _verify_version(row, item):
    require((str(row.modified) if row else "") == item.get("version", ""), "记录已有变化，请刷新后重新核对。")


def _reservations(anchor):
    site, day, meal = anchor
    return c.locked_rows(
        cal.BOOKING,
        dict(canteen=site, meal_date=day, meal_type=meal, stage=["in", list(cal.HELD)]),
        ["name", "applicant", "stage"],
    )


def _capacity(value, held):
    require(
        str(value).isascii() and str(value).isdigit() and len(str(value)) <= 3 and 0 <= int(value) <= 100,
        "名额须为 0 到 100 的整数，0 表示暂停新预约。",
    )
    require(int(value) == 0 or int(value) >= held, "名额不能低于已占用人数。可暂停新预约，已通过的预约仍保留。")
    return int(value)


def _change_slot(actor, co, data, item, anchor):
    permission(actor.manager)
    site, day, meal = anchor
    require(day >= getdate() and anchor in data.plans, "仅支持为今日及以后有效供餐餐次设置名额。")
    current = _quota(anchor)
    _verify_version(current, item)
    capacity = _capacity(item.get("capacity"), len(_reservations(anchor)))
    allow = item.get("parents", 0)
    require(allow in (0, 1), "请确认是否允许家长预约。")
    require(not allow or data.plans[anchor].public, "开放家长预约前请先公示本餐。")
    doc = current or frappe.new_doc(cal.QUOTA)
    doc.update(
        dict(
            company=co,
            canteen=site,
            meal_date=day,
            meal_type=meal,
            slot_key=cal.key("quota", *anchor),
            capacity=capacity,
            allow_parent=int(allow),
        )
    )
    doc.save(ignore_permissions=True)
    return doc.name


def _create(actor, co, data, item, anchor):
    site, day, meal = anchor
    permission(co in actor.visit)
    slot = _quota(anchor)
    require(
        slot
        and slot.company == co
        and cal._slot(slot) == anchor
        and cal.available(actor, anchor, data.plans.get(anchor), slot),
        "本餐尚未开放、已停供或已过期。",
    )
    _verify_version(slot, item)
    existing = c.locked_rows(
        cal.BOOKING,
        dict(applicant=actor.user, meal_date=day, meal_type=meal, stage=["in", list(cal.HELD)]),
        ["name"],
    )
    require(not existing, "您已预约同一天的这个餐次。")
    require(len(_reservations(anchor)) < slot.capacity, "本餐预约名额已满。")
    require(
        not any(r.companion == actor.user and cal._slot(r) == anchor for r in data.records),
        "您已提交本餐陪餐记录。",
    )
    doc = frappe.new_doc(cal.BOOKING)
    doc.update(
        dict(
            company=co,
            canteen=site,
            meal_date=day,
            meal_type=meal,
            applicant=actor.user,
            identity=actor.identity,
            stage="待审核",
        )
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def _booking(actor, co, item, anchor, lock=False):
    name = item.get("id")
    permission(isinstance(name, str) and name)
    filters = dict(name=name, company=co, canteen=anchor[0], meal_date=anchor[1], meal_type=anchor[2])
    if not actor.inspect:
        filters["applicant"] = actor.user
    permission(frappe.db.get_value(cal.BOOKING, filters, "name", for_update=lock))
    row = frappe.get_doc(cal.BOOKING, name, for_update=lock)
    permission(
        row.company == co and cal._slot(row) == anchor and (actor.inspect or row.applicant == actor.user)
    )
    _verify_version(row, item)
    return row


def _transition(row, action, actor, item, now):
    own = row.applicant == actor.user
    when = getdate(row.meal_date)
    require(when >= now.date(), "已过预约日期。")
    if action == "cancel":
        permission(own)
        require(row.stage in ("待审核", "已通过"), "只有签到前的有效预约可以取消。")
        return dict(stage="已取消", cancelled_at=now, check_code="")
    if action in ("approve", "reject"):
        permission(actor.manager and not own, "请由其他有权审核的负责人办理。")
        require(row.stage == "待审核", "预约已处理。")
        changes = dict(reviewer=actor.user, reviewed_at=now)
        if action == "approve":
            return dict(changes, stage="已通过", check_code=secrets.token_hex(4).upper())
        reason = item.get("reason")
        require(isinstance(reason, str) and 0 < len(reason.strip()) <= 200, "请填写 1 至 200 字的驳回原因。")
        return dict(changes, stage="已驳回", reason=reason.strip())
    permission(own and row.company in actor.visit)
    require(action == "signin" and row.stage == "已通过" and when == now.date(), "只能在预约当天签到。")
    code = item.get("code")
    require(
        isinstance(code, str)
        and len(code.strip()) == 8
        and code.isascii()
        and row.check_code
        and secrets.compare_digest(code.strip().upper(), row.check_code),
        "请核对学校现场提供的签到码。",
    )
    return dict(stage="已签到", checked_at=now, check_code="")


def validate_visit(doc):
    """Allow only this in-memory, server-constructed evaluation for the signed-in visitor."""
    ticket = _EVALUATION.get()
    if not ticket or ticket[0] is not doc:
        return False
    _, row, source = ticket
    permission(
        doc.doctype == c.COMPANION
        and row.applicant == doc.companion == frappe.session.user
        and row.company == doc.company
        and cal._slot(row) == cal._slot(doc)
        and row.checked_at
        and getdate(row.checked_at) == getdate(doc.meal_date) == getdate()
        and cal.source_of(doc) == source
        and doc.attested
        and not doc.photo
        and not doc.video
    )
    from tongjianyun.canteen_ops.safety import meal_evidence_date

    meal_evidence_date(doc.attended_at, doc.meal_date)
    return True


def _evaluate(actor, row, item, data, anchor):
    permission(row.applicant == actor.user and row.company in actor.visit)
    require(
        row.stage in ("已签到", "已评价") and row.checked_at and anchor[1] == getdate(),
        "请先本人到校签到，并在当日评价。",
    )
    require(
        not any(r.companion == actor.user and cal._slot(r) == anchor for r in data.records),
        "您已完成本餐评价，请勿重复提交。",
    )
    source = next((ref for ref in data.sources[anchor] if cal.key(*ref) == item.get("source")), None)
    require(source, "本餐尚未确认实供，或供餐来源发生变化，请刷新后核对。")
    text = item.get("feedback")
    require(isinstance(text, str) and 0 < len(text.strip()) <= 500, "请填写 1 至 500 字的陪餐意见。")
    require(
        item.get("evaluation") in ("满意", "需改进", "发现食品安全问题") and item.get("attested") == 1,
        "请选择评价并确认本人已参加本餐陪餐。",
    )
    doc = frappe.new_doc(c.COMPANION)
    doc.update(
        dict(
            company=row.company,
            canteen=row.canteen,
            meal_type=row.meal_type,
            meal_date=row.meal_date,
            companion=actor.user,
            attended_at=now_datetime(),
            evaluation=item["evaluation"],
            feedback=text.strip(),
            attested=1,
            meal_day=source[1] if source[0] == c.DAY else None,
            external_handover=source[1] if source[0] != c.DAY else None,
        )
    )
    # Native submission, duplicate detection and weekly workflow guards remain active.
    token = _EVALUATION.set((doc, row, source))
    try:
        doc.insert(ignore_permissions=True)
        doc.submit()
    finally:
        _EVALUATION.reset(token)
    from tongjianyun.tongjianyun_mobile.field import finish_visit
    finish_visit(row, doc)
    return dict(stage="已评价", companion_record=doc.name)


ACTIONS = {
    "capacity": "调整陪餐名额",
    "book": "申请陪餐",
    "approve": "通过陪餐预约",
    "reject": "驳回陪餐预约",
    "cancel": "取消陪餐预约",
    "signin": "陪餐签到",
    "evaluate": "提交陪餐评价",
}


@frappe.whitelist(methods=["POST"])
def change(data):
    item, anchor = _input(data)
    action = item.get("action")
    require(isinstance(action, str) and action in ACTIONS, "请选择有效操作。")
    actor, co, calendar = _context(item, anchor, write=True)
    if action == "capacity":
        target = _change_slot(actor, co, calendar, item, anchor)
    elif action == "book":
        target = _create(actor, co, calendar, item, anchor)
    else:
        row = _booking(actor, co, item, anchor, lock=True)
        if action in ("approve", "signin", "evaluate"):
            require(anchor in calendar.plans, "餐次已取消或停供，不能继续办理。")
        if action == "approve":
            limit = _quota(anchor)
            require(
                limit and limit.company == co and limit.capacity >= len(_reservations(anchor)),
                "预约已暂停或名额不足，请先核对本餐名额。",
            )
            require(
                row.identity != "家长" or (limit.allow_parent and calendar.plans[anchor].public),
                "请先核对公示和家长预约设置。",
            )
        if action == "evaluate":
            changes = _evaluate(actor, row, item, calendar, anchor)
        else:
            changes = _transition(row, action, actor, item, now_datetime())
        row.update(changes)
        row.save(ignore_permissions=True)
        target = row.name
    directory._event(ACTIONS[action], target, str(anchor[1]) + " · " + anchor[2], co)
    return True


@frappe.whitelist(methods=["POST"])
def code(data):
    item, anchor = _input(data)
    actor = cal.scope(item["mode"], anchor[0])
    permission(actor.manager)
    co = actor.sites[anchor[0]].company
    row = _booking(actor, co, item, anchor)
    permission(row.applicant != actor.user and row.stage == "已通过" and anchor[1] == getdate())
    directory._event("核对陪餐签到码", row.name, str(anchor[1]) + " · " + anchor[2], co)
    return row.check_code


def _record(actor, calendar, anchor, token):
    record = next(
        (r for r in calendar.records if cal._slot(r) == anchor and cal.key("record", r.name) == token), None
    )
    permission(record and (actor.inspect or record.companion == actor.user))
    return record


def _file(record, field):
    permission(field in ("photo", "video"))
    path = record.get(field)
    if not path or not path.startswith("/private/files/"):
        return None
    files = cal._rows(
        "File",
        dict(
            is_private=1,
            is_folder=0,
            attached_to_doctype=c.COMPANION,
            attached_to_name=record.name,
            file_url=path,
        ),
        "name attached_to_field",
    )
    return next((r.name for r in files if r.attached_to_field in (None, "", field)), None)


@frappe.whitelist(methods=["GET"])
def detail(data):
    item, anchor = _input(data)
    actor, co, calendar = _context(item, anchor)
    plan = calendar.plans.get(anchor)
    menu = plan.public if plan and actor.mode == cal.FAMILY else (plan.menu if plan else "")
    if item.get("kind") == "booking":
        row = _booking(actor, co, item, anchor)
        return dict(menu=menu, reason=row.reason or "")
    ref = _record(actor, calendar, anchor, item.get("id"))
    doc = frappe.get_doc(c.COMPANION, ref.name)
    permission(doc.company == co and cal._slot(doc) == anchor and doc.docstatus == 1)
    media = [field for field in ("photo", "video") if co in actor.media and _file(doc, field)]
    native = actor.mode != cal.FAMILY and actor.inspect and frappe.has_permission(c.COMPANION, "read", doc=doc)
    return dict(menu=menu, feedback=doc.feedback, media=media, native=doc.name if native else "")


def _mime(raw, field):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_MEDIA, "影像为空或超过 24 MB。")
    if field == "photo":
        for prefix, kind in ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png")):
            if raw.startswith(prefix):
                return kind
        if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            return "image/webp"
    elif field == "video":
        if raw[4:8] == b"ftyp":
            return "video/mp4"
        if raw.startswith(b"\x1a\x45\xdf\xa3"):
            return "video/webm"
    frappe.throw("仅支持 JPEG、PNG、WebP 照片和 MP4、WebM 视频。")


@frappe.whitelist(methods=["POST"])
def media(data):
    item, anchor = _input(data)
    actor, co, calendar = _context(item, anchor)
    permission(co in actor.media, "须单独授权查看本校陪餐现场影像。")
    ref = _record(actor, calendar, anchor, item.get("id"))
    doc = frappe.get_doc(c.COMPANION, ref.name)
    permission(doc.company == co and cal._slot(doc) == anchor and doc.docstatus == 1)
    field = item.get("field")
    file_id = _file(doc, field)
    permission(file_id)
    attachment = frappe.get_doc("File", file_id)
    permission(
        attachment.is_private
        and not attachment.is_folder
        and attachment.attached_to_doctype == c.COMPANION
        and attachment.attached_to_name == doc.name
        and attachment.attached_to_field in (None, "", field)
        and attachment.file_url == doc.get(field)
    )
    require((attachment.file_size or 0) <= MAX_MEDIA, "现场影像超过 24 MB。")
    raw = attachment.get_content()
    mime = _mime(raw, field)
    directory._event("查看陪餐现场影像", doc.name, field, co)
    return dict(mime=mime, content=base64.b64encode(raw).decode("ascii"))
