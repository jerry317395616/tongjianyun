"""Complaint register. Resolve the actor and school again on every request."""

import base64
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime, today
from frappe.utils.file_manager import save_file

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.tongjianyun_supervision import (
    alarm_input,
    diet_files,
    directory,
    regional_board as board,
    warning_rules,
)

DT = "Tongjianyun Complaint"
CHANNELS = ("食谱公示", "电话", "现场", "线上", "其他")
CATEGORIES = ("菜品与营养", "食品安全", "供餐服务", "收费与结算", "其他")
STAGES = ("待受理", "处理中", "待复核", "已办结")
FILTERS = ("未办结", "期限内未结", "逾期未结", "已督办", *STAGES)
HANDLERS = (roles.DIRECTOR, roles.HEALTH, roles.SAFETY)
FIELDS = "name company canteen channel category received_on due_date stage escalated closed_on creation"
DAYS = 3


def _text(value, size=1500, optional=False):
    c.require(
        isinstance(value, str)
        and len(value) <= size
        and (optional or value.strip())
        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f<>]", value),
        f"请填写有效内容（最多 {size} 字，不能包含尖括号）。",
    )
    return value.strip()


def _date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        frappe.throw("请填写有效日期。")


def _mask(text, name=""):
    text = str(text or "")
    if name:
        text = text.replace(name, "＊＊")
    text = re.sub(r"[\w.+-]+@[\w.-]+", "＊＊", text)
    return re.sub(r"(?:\d[ \-()]*){7,}[Xx]?", "＊＊", text)


def local_sites(user=None):
    from tongjianyun.tongjianyun_supervision import menu_access

    user = user or frappe.session.user
    if user == "Guest" or not frappe.db.table_exists(DT):
        return {}
    filters = dict(disabled=0)
    if user != "Administrator" and not roles.is_app_admin(user):
        assigned = set(frappe.get_roles(user))
        if not assigned.intersection(HANDLERS) or assigned.intersection(
            (*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES)
        ):
            return {}
        blocked, _ = menu_access.restrictions(user)
        companies = business_admin.allowed_companies(user) - blocked.get(
            "Page:school-complaints", set()
        )
        if not companies:
            return {}
        filters["company"] = board._inside(companies)
        sites = c.allowed_values(c.CANTEEN, user)
        if sites:
            filters["name"] = board._inside(sites)
    return {
        r.name: dict(company=r.company, title=r.canteen_name or r.name)
        for r in board._rows(c.CANTEEN, filters, "name company canteen_name")
    }


def _schools(mode):
    c.permission(mode in ("school", "regional"))
    result = {}
    if mode == "school":
        manager = _manager()
        for site, r in local_sites().items():
            school = result.setdefault(
                r["company"],
                dict(
                    id=r["company"],
                    title=r["company"],
                    area="",
                    sites={},
                    rights={"complaint_contact", "complaint_media"}
                    if manager
                    else set(),
                ),
            )
            school["sites"][site] = r["title"]
    else:
        profiles, _ = directory._records(*board._scope())
        for r in profiles:
            if r["company"] and not r["disabled"] and "complaints" in r["rights"]:
                result[r["company"]] = dict(
                    id=r["company"],
                    title=r["school_name"],
                    area=r["area_label"] or "未划区",
                    rights=set(r["rights"]),
                    sites={},
                )
        if result:
            for r in board._rows(
                c.CANTEEN,
                dict(company=board._inside(result)),
                "name company canteen_name",
            ):
                if r.company in result:
                    result[r.company]["sites"][r.name] = r.canteen_name or r.name
    c.permission(result, "请核对学校范围及投诉办理或监管授权。")
    return result


def _manager():
    return (
        frappe.session.user == "Administrator"
        or roles.is_app_admin(frappe.session.user)
        or roles.DIRECTOR in frappe.get_roles()
    )


def _row(doc, school, now):
    due = getdate(doc.due_date)
    return dict(
        id=doc.name,
        company=doc.company,
        school=school["title"],
        site=doc.canteen,
        canteen=school["sites"][doc.canteen],
        category=doc.category,
        channel=doc.channel,
        date=str(doc.received_on),
        due=str(due),
        stage=doc.stage,
        supervised=bool(doc.escalated),
        closed=str(doc.closed_on or ""),
        late=doc.stage != "已办结" and due < now,
        days=max(0, ((getdate(doc.closed_on) if doc.closed_on else now) - due).days),
    )


def _match(r, status):
    if status == "未办结":
        return r["stage"] != "已办结"
    if status == "期限内未结":
        return r["stage"] != "已办结" and not r["late"]
    if status == "逾期未结":
        return r["late"]
    if status == "已督办":
        return r["supervised"]
    return not status or status == r["stage"]


def _stats(rows):
    n = len(rows)
    closed = sum(r["stage"] == "已办结" for r in rows)
    late = sum(r["late"] for r in rows)
    return dict(
        total=n,
        closed=closed,
        pending=n - closed,
        late=late,
        rate=round(100 * closed / n, 1) if n else None,
        late_rate=round(100 * late / n, 1) if n else None,
    )


def _analysis(rows, schools):
    by_school = defaultdict(list)
    months = defaultdict(list)
    for row in rows:
        by_school[row["company"]].append(row)
        months[row["date"][:7]].append(row)
    rank = [
        dict(id=k, title=s["title"], **_stats(by_school[k])) for k, s in schools.items()
    ]
    return dict(
        ranking=sorted(rank, key=lambda r: (-r["total"], -r["late"], r["title"])),
        months=[dict(title=k, **_stats(months[k])) for k in sorted(months)],
        categories=Counter(r["category"] for r in rows),
        channels=Counter(r["channel"] for r in rows),
    )


def _query(filters):
    data = directory._object(filters)
    q = frappe._dict(
        {
            key: _text(data.get(key, ""), 160, True)
            for key in (
                "mode",
                "view",
                "company",
                "area",
                "site",
                "category",
                "channel",
                "status",
                "start",
                "end",
                "search",
            )
        }
    )
    c.require(
        q.view in ("", "supervise", "analysis")
        and q.category in ("", *CATEGORIES)
        and q.channel in ("", *CHANNELS)
        and q.status in ("", *FILTERS),
        "请核对筛选条件。",
    )
    now = getdate(today())
    if q.start and q.end:
        c.require(_date(q.start) <= _date(q.end), "请选择正确的起止日期。")
    schools = _schools(q.mode)
    selected = {
        k: s
        for k, s in schools.items()
        if (not q.company or q.company == k) and (not q.area or s["area"] == q.area)
    }
    c.permission(
        selected
        and (not q.site or q.company and q.site in selected[q.company]["sites"])
    )
    f = dict(company=board._inside(selected))
    for key, field in (
        ("category", "category"),
        ("channel", "channel"),
        ("site", "canteen"),
    ):
        if q[key]:
            f[field] = q[key]
    if q.start or q.end:
        f["received_on"] = (
            "between",
            [
                _date(q.start) if q.start else date(1900, 1, 1),
                _date(q.end) if q.end else now,
            ],
        )
    rows = []
    for doc in board._rows(DT, f, FIELDS):
        if (
            doc.company not in selected
            or doc.canteen not in selected[doc.company]["sites"]
        ):
            continue
        row = _row(doc, selected[doc.company], now)
        if _match(row, q.status) and (
            not q.search
            or q.search.lower()
            in " ".join(row[k] for k in ("id", "school", "canteen")).lower()
        ):
            rows.append(row)
    if q.view == "supervise":
        rows.sort(
            key=lambda r: (r["stage"] == "已办结", not r["late"], r["due"], r["id"])
        )
    else:
        rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return q, schools, selected, rows, now


@frappe.whitelist(methods=["POST"])
def dashboard(filters, page=1):
    q, schools, selected, rows, now = _query(filters)
    size = 20
    page = max(1, min(cint(page), (len(rows) + size - 1) // size))
    visible = [
        {k: r[k] for k in ("id", "title", "area", "sites")} for r in schools.values()
    ]
    return dict(
        schools=visible,
        filters=q,
        stats=_stats(rows),
        page=page,
        size=size,
        today=str(now),
        default_due=str(now + timedelta(days=DAYS)),
        categories=CATEGORIES,
        channels=CHANNELS,
        statuses=FILTERS,
        rows=rows[(page - 1) * size : page * size],
        analysis=_analysis(rows, selected) if q.view == "analysis" else None,
        can_export=all("complaint_export" in s["rights"] for s in selected.values()),
    )


def _csv_cell(value):
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


@frappe.whitelist(methods=["POST"])
def export_register(filters):
    q, _, selected, rows, _ = _query(filters)
    c.permission(
        q.mode == "regional"
        and all("complaint_export" in s["rights"] for s in selected.values())
    )
    c.require(0 < len(rows) <= 10000, "请选择 1 至 10000 条记录导出。")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "投诉编号",
            "学校",
            "食堂",
            "收到日期",
            "渠道",
            "类别",
            "办理期限",
            "状态",
            "已督办",
            "超期天数",
            "办结日期",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _csv_cell(r[k])
                for k in (
                    "id",
                    "school",
                    "canteen",
                    "date",
                    "channel",
                    "category",
                    "due",
                    "stage",
                )
            ]
            + ["是" if r["supervised"] else "否", r["days"], r["closed"]]
        )
    for co, count in Counter(r["company"] for r in rows).items():
        directory._event("导出投诉台账", co, f"{count} 条", co)
    return output.getvalue()


def home_counts(companies, sites, now):
    result = defaultdict(Counter)
    if companies and sites and frappe.db.table_exists(DT):
        for r in board._rows(
            DT,
            dict(company=board._inside(companies), stage=("!=", "已办结")),
            "company canteen due_date",
        ):
            if (
                r.company in companies
                and r.canteen in sites
                and sites[r.canteen][0].company == r.company
            ):
                result[r.company][
                    "late" if getdate(r.due_date) < now else "pending"
                ] += 1
    return result


def _history(doc, action, note=""):
    history = json.loads(doc.history or "[]")
    history.append(
        dict(
            time=str(now_datetime())[:19],
            action=action,
            note=note,
            actor=frappe.session.user,
        )
    )
    doc.history = json.dumps(history, ensure_ascii=False)


def _create(
    company,
    site,
    channel,
    category,
    content,
    received,
    due,
    source=None,
    contact="",
    phone="",
):
    doc = frappe.get_doc(
        dict(
            doctype=DT,
            company=company,
            canteen=site,
            stage="待受理",
            channel=channel,
            category=category,
            received_on=received,
            due_date=due,
            content=content,
            contact_name=contact,
            phone=phone,
            opinion_id=source.name if source else "",
            source_key="opinion:" + source.name
            if source
            else "manual:" + frappe.generate_hash(length=25),
            finding_id=source.finding if source else "",
        )
    )
    _history(doc, "收到投诉", channel)
    doc.insert(ignore_permissions=True)
    if source:
        source.db_set("complaint_id", doc.name, update_modified=False)
    directory._event("登记投诉", doc.name, channel, company)
    return doc


def from_family(doc):
    c.permission(
        doc.doctype == ops.OPINION and not doc.complaint_id and not doc.docstatus
    )
    return _create(
        doc.company,
        doc.canteen,
        "食谱公示",
        doc.category,
        doc.opinion,
        getdate(doc.service_date),
        getdate(doc.service_date) + timedelta(days=DAYS),
        source=doc,
    )


@frappe.whitelist(methods=["POST"])
def convert(opinion):
    directory._locked()
    doc = c.linked(ops.OPINION, _text(opinion, 140), "write", lock=True)
    c.permission(local_sites().get(doc.canteen, {}).get("company") == doc.company)
    c.require(
        not doc.docstatus and not doc.complaint_id, "仅可将尚未处理的意见登记为投诉。"
    )
    return from_family(doc).name


def _attach(doc, field, picture):
    if not picture:
        return
    raw = alarm_input.normalized(diet_files.decode(picture, 5 * 1024 * 1024))
    f = save_file(
        "case-" + frappe.generate_hash(length=20) + ".jpg",
        raw,
        DT,
        doc.name,
        is_private=1,
    )
    c.require(
        f.is_private
        and f.attached_to_doctype == DT
        and f.attached_to_name == doc.name
        and f.file_url.startswith("/private/files/"),
        "图片未能安全保存。",
    )
    doc.db_set(field, f.name)


@frappe.whitelist(methods=["POST"])
def register(data, picture=""):
    directory._locked()
    d = directory._object(data)
    company = _text(d.get("company"), 140)
    site = _text(d.get("site"), 140)
    c.permission(local_sites().get(site, {}).get("company") == company)
    c.require(
        d.get("channel") in CHANNELS[1:] and d.get("category") in CATEGORIES,
        "请核对投诉渠道和类别。",
    )
    received, due = _date(d.get("date")), _date(d.get("due"))
    c.require(
        received <= getdate(today()) and received <= due,
        "收到日期不能晚于今天，办理期限不得早于收到日期。",
    )
    phone = _text(d.get("phone", ""), 30, True)
    c.require(not phone or re.fullmatch(r"[\d +()\-]{5,30}", phone), "请核对联系电话。")
    doc = _create(
        company,
        site,
        d["channel"],
        d["category"],
        _text(d.get("content")),
        received,
        due,
        contact=_text(d.get("contact", ""), 60, True),
        phone=phone,
    )
    _attach(doc, "evidence", picture)
    return doc.name


def _one(mode, uid, lock=False):
    schools = _schools(mode)
    key = _text(uid, 140)
    row = frappe.db.get_value(
        DT, key, ["company", "canteen"], as_dict=True, for_update=lock
    )
    c.permission(
        row and row.company in schools and row.canteen in schools[row.company]["sites"]
    )
    doc = frappe.get_doc(DT, key)
    c.permission(doc.company == row.company and doc.canteen == row.canteen)
    return doc, schools[doc.company]


def _actions(doc, mode, rights):
    if doc.stage == "已办结":
        return []
    user = frappe.session.user
    actions = []
    if mode == "regional":
        if "complaint_follow" in rights:
            actions.append("督办")
        review = "complaint_review" in rights
    else:
        if doc.stage in ("待受理", "处理中") and _manager():
            actions.append("受理分派" if doc.stage == "待受理" else "重新分派")
        if doc.stage == "处理中" and user == doc.assignee:
            actions.append("答复并提请复核")
        review = _manager() and not doc.escalated
    if doc.stage == "待复核" and review and user != doc.assignee:
        actions += ["退回处理", "复核办结"]
    return actions


def _candidates(doc):
    staff = warning_rules.staff(doc.company)
    if frappe.session.user == "Administrator" or roles.is_app_admin(
        frappe.session.user
    ):
        staff["self"] = dict(
            id=frappe.session.user, label="本人", sites=set(), roles=[roles.ADMIN]
        )
    result = {}
    for k, r in staff.items():
        u = r["id"]
        if (
            not set(r["roles"]).intersection((*HANDLERS, roles.ADMIN))
            or r["sites"]
            and doc.canteen not in r["sites"]
        ):
            continue
        if local_sites(u).get(doc.canteen, {}).get("company") != doc.company:
            continue
        if doc.opinion_id and not frappe.has_permission(
            ops.OPINION, "submit", doc=doc.opinion_id, user=u
        ):
            continue
        if doc.category == "食品安全" and not frappe.has_permission(
            c.FINDING, "write", user=u
        ):
            continue
        result[k] = r
    return result


def _finding(doc, lock=False):
    if not doc.finding_id:
        return None
    f = frappe.db.get_value(
        c.FINDING,
        doc.finding_id,
        [
            "name",
            "company",
            "canteen",
            "progress",
            "source_type",
            "source",
            "finding_key",
            "docstatus",
            "assigned_to",
        ],
        as_dict=True,
        for_update=lock,
    )
    c.permission(
        f
        and f.company == doc.company
        and f.canteen == doc.canteen
        and f.docstatus != 2
        and (
            (
                doc.opinion_id
                and f.source_type == ops.OPINION
                and f.source == doc.opinion_id
            )
            or (
                not doc.opinion_id
                and f.source_type == c.CANTEEN
                and f.source == doc.canteen
                and f.finding_key == "TJC-" + doc.name
            )
        ),
        "关联整改记录失效，请核对来源及学校。",
    )
    return f


def _allowed(doc, mode, s):
    extra = mode == "school" and doc.assignee == frappe.session.user
    return (
        extra or "complaint_contact" in s["rights"],
        extra or "complaint_media" in s["rights"],
    )


@frappe.whitelist(methods=["POST"])
def detail(mode, uid):
    doc, s = _one(mode, uid)
    actions = _actions(doc, mode, s["rights"])
    row = _row(doc, s, getdate(today()))
    candidates = _candidates(doc) if any(k.endswith("分派") for k in actions) else {}
    f = _finding(doc)
    contact, media = _allowed(doc, mode, s)
    history = json.loads(doc.history)
    actors = {x["actor"] for x in history} | {doc.assignee}
    names = {
        r.name: r.full_name
        for r in board._rows(
            "User", dict(name=board._inside(actors - {None, ""})), "name full_name"
        )
    }

    def label(key):
        if key == "Guest":
            return "家长"
        return _mask(names.get(key)) or "经办人员"

    for event in history:
        event["actor"] = label(event["actor"])
        event["note"] = _mask(event["note"], doc.contact_name)
    row.update(
        version=str(doc.modified),
        actions=actions,
        history=history,
        handler=label(doc.assignee) if doc.assignee else "",
        candidates=[dict(value=k, label=r["label"]) for k, r in candidates.items()],
        content=_mask(doc.content, doc.contact_name),
        result=_mask(doc.result, doc.contact_name),
        reply=_mask(doc.reply, doc.contact_name),
        has_contact=bool(doc.contact_name or doc.phone),
        contact_allowed=contact,
        media_allowed=media,
        images=[key for key in ("evidence", "proof") if doc.get(key)],
        finding=f.progress if f else "",
        finding_id=f.name
        if mode == "school"
        and f
        and frappe.has_permission(c.FINDING, "read", doc=f.name)
        else "",
    )
    directory._event("查看投诉详情", doc.name, mode, doc.company)
    return row


@frappe.whitelist(methods=["POST"])
def sensitive(mode, uid, kind):
    doc, s = _one(mode, uid)
    contact, media = _allowed(doc, mode, s)
    if kind == "contact":
        c.permission(contact)
        directory._event("查看投诉联系方式", doc.name, mode, doc.company)
        return dict(contact=doc.contact_name, phone=doc.phone)
    c.permission(media and kind in ("evidence", "proof") and doc.get(kind))
    f = frappe.get_doc("File", doc.get(kind))
    c.permission(
        f.is_private
        and f.attached_to_doctype == DT
        and f.attached_to_name == doc.name
        and f.file_url.startswith("/private/files/")
        and (f.file_size or 0) <= 15 * 1024 * 1024
    )
    directory._event("查看投诉图片", doc.name, kind, doc.company)
    return base64.b64encode(
        alarm_input.normalized(f.get_content(), preview=True)
    ).decode("ascii")


def _assign(doc, candidate, due):
    person = _candidates(doc).get(_text(candidate, 140))
    c.permission(person, "请选择该校食堂有办理权限的责任人。")
    doc.assignee = person["id"]
    deadline = _date(due)
    c.require(
        deadline >= getdate(doc.received_on) and deadline <= getdate(doc.due_date),
        "可提前办理期限，不能延后原期限或早于收到日期。",
    )
    doc.due_date = deadline
    doc.stage = "处理中"
    if doc.category == "食品安全":
        f = _finding(doc, True)
        if not f:
            finding = frappe.get_doc(
                dict(
                    doctype=c.FINDING,
                    company=doc.company,
                    canteen=doc.canteen,
                    finding_key="TJC-" + doc.name,
                    source_type=ops.OPINION if doc.opinion_id else c.CANTEEN,
                    source=doc.opinion_id or doc.canteen,
                    finding_title="食品安全投诉处理",
                    category="食品安全",
                    description="请在本校投诉办理核查食品安全问题，投诉编号 "
                    + doc.name,
                    assigned_to=doc.assignee,
                    due_date=deadline,
                    progress="待整改",
                )
            )
            finding.flags.generated_finding = True
            finding.insert(ignore_permissions=True)
            doc.finding_id = finding.name
            if doc.opinion_id:
                frappe.db.set_value(
                    ops.OPINION, doc.opinion_id, "finding", finding.name
                )
        elif f.progress == "待整改":
            finding = c.linked(c.FINDING, f.name, "write", lock=True)
            finding.assigned_to = doc.assignee
            finding.due_date = min(getdate(finding.due_date), deadline)
            finding.save()
    return f"{person['label']} · 办理期限 {deadline}"


def _answered(doc):
    if doc.category == "食品安全" or doc.finding_id:
        finding = _finding(doc, True)
        c.require(
            finding and finding.progress == "已销项", "请先完成关联整改及独立复核销项。"
        )


def _reply(doc, data):
    _answered(doc)
    doc.result = _text(data.get("result"))
    doc.reply = _text(data.get("reply"))
    if doc.opinion_id:
        source = c.linked(ops.OPINION, doc.opinion_id, lock=True)
        c.permission(
            source.company == doc.company
            and source.canteen == doc.canteen
            and source.complaint_id == doc.name
            and source.docstatus != 2
            and (source.finding or "") == (doc.finding_id or "")
        )
        if not source.docstatus:
            source.reply = doc.reply
            if doc.finding_id:
                source.assigned_to = doc.assignee
                source.due_date = doc.due_date
            token = ops.complaint_reply.set(source.name)
            try:
                source.submit()
            finally:
                ops.complaint_reply.reset(token)
    doc.stage = "待复核"


@frappe.whitelist(methods=["POST"])
def process(mode, uid, action, version, data, picture=""):
    directory._locked()
    doc, s = _one(mode, uid, True)
    c.require(str(doc.modified) == version, "投诉已更新，请刷新后重新核对。")
    c.permission(
        action in _actions(doc, mode, s["rights"]), "当前状态或岗位无法执行此操作。"
    )
    payload = directory._object(data)
    note = ""
    if action in ("受理分派", "重新分派"):
        note = _assign(doc, payload.get("assignee"), payload.get("due"))
    elif action == "答复并提请复核":
        _reply(doc, payload)
        if picture:
            c.require(not doc.proof, "已留存的办理凭证不可覆盖。")
            _attach(doc, "proof", picture)
        note = doc.result + "\n答复：" + doc.reply
    else:
        note = _text(payload.get("note"), 600)
        if action == "督办":
            doc.escalated = 1
        elif action == "退回处理":
            doc.stage = "处理中"
        elif action == "复核办结":
            _answered(doc)
            doc.stage = "已办结"
            doc.closed_on = today()
    _history(doc, action, note)
    doc.save(ignore_permissions=True)
    directory._event("投诉" + action, doc.name, doc.stage, doc.company)
    return doc.stage
