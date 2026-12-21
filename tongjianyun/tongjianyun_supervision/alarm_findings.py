"""AI alerts use native school rectification records without granting cross-school Desk writes."""

import json
from contextvars import ContextVar
from hashlib import sha256

import frappe
from frappe.utils import getdate, now_datetime, today

from tongjianyun.canteen_ops import common as c, issue_center
from tongjianyun.tongjianyun_supervision import alarm_input as incoming, directory

_WRITE = ContextVar("tjy_alarm_write", default=None)
LOCKED = ("assigned_to", "due_date", "finding_title", "review_note")
STALE = "记录已变化，请刷新报警详情后核对。"


def key(doc):
    if getattr(doc, "warning_issue", False):
        return "TJW-" + doc.name
    return ("TJL-" if getattr(doc, "ledger_issue", False) else "TJA-") + doc.name


def matches(doc, f):
    return (
        f
        and f.name == doc.finding_id
        and f.company == doc.company
        and f.canteen == doc.canteen
        and f.source_type == c.CANTEEN
        and f.source == doc.canteen
        and f.finding_key == key(doc)
        and f.docstatus != 2
    )


def version(doc, f=None):
    return sha256(
        f"{doc.name}|{doc.modified}|{doc.decision}|{doc.finding_id}|{f.modified if f else ''}".encode()
    ).hexdigest()


def state(doc, f=None):
    if doc.decision != "已确认":
        return doc.decision
    if not doc.finding_id:
        return "待下发"
    if not matches(doc, f):
        return "待核对"
    return {
        "待复核": "待复核",
        "已销项": "已闭环",
        "待整改": "整改中" if f.rectification or f.review_note else "待整改",
    }.get(f.progress, "待核对")


def _save(doc, f, regional):
    token = _WRITE.set((f, doc, regional))
    try:
        f.flags.generated_finding = True
        f.flags.advance_progress = True
        f.save(ignore_permissions=regional)
    finally:
        _WRITE.reset(token)


def authorized_write(f):
    """Only exact in-memory objects constructed after school/role checks can bypass local Desk scope."""
    ticket = _WRITE.get()
    if ticket and ticket[0] is f:
        _, doc, regional = ticket
        c.permission(
            f.company == doc.company
            and f.canteen == f.source == doc.canteen
            and f.source_type == c.CANTEEN
            and f.finding_key == key(doc)
            and (not doc.finding_id or f.name == doc.finding_id)
        )
        return regional
    old = f.get_doc_before_save()
    c.permission(
        old
        and old.assigned_to == frappe.session.user
        and old.progress == f.progress == "待整改"
        and all(str(old.get(k) or "") == str(f.get(k) or "") for k in LOCKED),
        "监管整改由指定责任人补充证据，核实和复核请在区域监管中心办理。",
    )
    return False


def linked(doc, lock=False):
    if not doc.finding_id:
        return
    f = frappe.get_doc(c.FINDING, doc.finding_id, for_update=lock)
    c.permission(matches(doc, f), STALE)
    return f


def submit(f, action):
    c.require(action == "提交整改", "请在区域监管中心对应的整改页复核。")
    c.permission(f.assigned_to == frappe.session.user, "请由指定的整改责任人提交。")
    c.require(
        f.progress == "待整改" and (f.rectification or "").strip(),
        "请先保存整改说明和照片。",
    )
    ledger = f.finding_key.startswith("TJL-")
    warning = f.finding_key.startswith("TJW-")
    if warning or ledger:
        doc = frappe._dict(name=f.finding_key[4:], company=f.company, canteen=f.canteen,
                           ledger_issue=ledger, warning_issue=warning, finding_id=f.name)
        c.permission(matches(doc, f))
    else:
        doc = frappe.get_doc(incoming.DT, f.finding_key[4:])
        c.permission(matches(doc, f) and doc.decision == "已确认")
    c.attached_file(f, f.evidence, required=True, image=True)
    incoming.picture(doc, "整改", f)
    f.progress = "待复核"
    _save(doc, f, False)
    directory._event("预警整改提交" if warning else "台账整改提交" if ledger else "报警整改提交", doc.name, f.name, doc.company)
    return f.progress


def candidates(doc):
    return issue_center._school_writers(
        frappe._dict(company=doc.company, name=doc.canteen)
    )


def _assign(doc, assignee, due):
    c.permission(
        assignee in {r["value"] for r in candidates(doc)},
        "请选择本校该食堂可办理整改的责任人。",
    )
    c.require(
        isinstance(due, str) and due and getdate(due) >= getdate(today()),
        "整改期限不能早于今天。",
    )
    ledger = getattr(doc, "ledger_issue", False) or getattr(doc, "warning_issue", False)
    f = frappe.get_doc(
        dict(
            doctype=c.FINDING,
            company=doc.company,
            canteen=doc.canteen,
            source_type=c.CANTEEN,
            source=doc.canteen,
            finding_key=key(doc),
            assigned_to=assignee,
            due_date=due,
            category=doc.category if getattr(doc, "warning_issue", False) else "食品安全",
            progress="待整改",
            finding_title=doc.title if ledger else f"AI 报警 · {doc.alarm_type} · {doc.point_label}",
            description=doc.description if ledger else f"{doc.occurred_at} {doc.zone} / {doc.point_label}，{doc.alarm_type}（{doc.severity}）。报警单 {doc.name}，请上传整改照片。",
        )
    )
    _save(doc, f, True)
    c.permission(
        frappe.has_permission(c.FINDING, "write", doc=f, user=assignee),
        "该账号无法办理此食堂的整改。",
    )
    doc.finding_id = f.name
    return f


def process(doc, school, expected, action, note, assignee, due):
    f = linked(doc, lock=True)
    c.require(expected == version(doc, f), STALE)
    before = state(doc, f)
    review = action in ("通过", "退回")
    c.permission(
        school["alarm_image"] and school["alarm_review" if review else "alarm_handle"]
    )
    c.require(
        action in ("确认", "误报", "下发整改", "通过", "退回"), "请选择办理动作。"
    )
    c.require(
        isinstance(note, str)
        and len(note.strip()) <= 300
        and not any(v in note for v in ("<", ">", "://")),
        "请填写不超过 300 字的说明。",
    )
    note = note.strip()
    c.require(note or action in ("确认", "下发整改"), "请填写误报原因或复核意见。")
    if review:
        c.require(before == "待复核", STALE)
        c.permission(
            f.assigned_to != frappe.session.user, "请由整改责任人以外的监管人员复核。"
        )
        if action == "通过":
            incoming.picture(doc, "整改", f)
        f.progress = "已销项" if action == "通过" else "待整改"
        f.review_note = note
        _save(doc, f, True)
    elif action == "下发整改":
        c.require(before == "待下发", STALE)
        f = _assign(doc, assignee, due)
    else:
        c.require(before == "待确认", STALE)
        incoming.picture(doc, "抓拍")
        doc.decision = "误报" if action == "误报" else "已确认"
    history = json.loads(doc.history or "[]")
    history.append(
        dict(
            action=action,
            note=note,
            by=frappe.session.user,
            at=str(now_datetime())[:19],
        )
    )
    doc.history = json.dumps(history, ensure_ascii=False)
    doc.save(ignore_permissions=True)
    directory._event("AI 报警·" + action, doc.name, doc.finding_id or "", doc.company)
    return state(doc, f)
