"""Bulletins are immutable once submitted. Each decision rechecks issuer, scope and version."""

from datetime import date
import hashlib
import json

import frappe
from frappe.utils import cint, getdate, now_datetime

from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import (
    diet_files as files,
    diet_scope as access,
    directory,
    geography,
    meal_prices as prices,
    regional_board as board,
)

FIELDS = "name owner area_code agency reference_no currency valid_from valid_to stage recipients reviewer published_at withdrawn_at modified file_kind"
ACTIONS = {"待审核": ("审核通过", "驳回", "撤回"), "已审核": ("发布", "撤回"), "已发布": ("撤销",)}
STATES = {"审核通过": "已审核", "驳回": "已驳回", "发布": "已发布", "撤回": "已撤回", "撤销": "已撤销"}


def single(company):
    return "school-" + hashlib.sha256(company.encode()).hexdigest()


def areas(schools, admin):
    choices = access.jurisdictions(schools, admin)
    if admin:
        for co, s in schools.items():
            key = single(co)
            choices[key] = dict(code=key, title="单校 · " + s["title"], level="学校", schools=[co])
    return choices


def membership(companies):
    location = geography.locations(companies)
    return {
        co: {
            single(co): 3,
            **{a: i for i, a in enumerate(location.get(co, {}).get("codes", [])) if i in (1, 2)},
        }
        for co in companies
    }


def _targeted(row, paths):
    return [co for co in json.loads(row.recipients) if row.area_code in paths.get(co, {})]


def _decision(row, user, editor):
    if not editor:
        return []
    available = ACTIONS.get(row.stage, ())
    if row.owner == user:
        return [a for a in available if a in ("撤回", "发布", "撤销") and row.reviewer != user]
    return [a for a in available if a in ("审核通过", "驳回", "撤销") or (a == "发布" and row.reviewer != user)]


def _card(row, paths, choices, user, admin):
    target = _targeted(row, paths)
    if not target and not admin:
        return None
    area = choices.get(row.area_code)
    covered = bool(area and set(area["schools"]) == set(json.loads(row.recipients)) == set(target))
    editor = covered or (admin and row.stage == "已发布")
    if row.stage not in ("已发布", "已撤销") and not (covered or admin):
        return None
    return dict(
        id=row.name,
        agency=row.agency,
        reference=row.reference_no,
        currency=row.currency,
        schools=target,
        start=str(row.valid_from),
        end=str(row.valid_to),
        stage=row.stage,
        version=str(row.modified),
        published=str(row.published_at or ""),
        kind=row.file_kind or "",
        actions=_decision(row, user, editor),
        scope_changed=bool((admin or area) and not covered),
    )


def _period(first, last):
    try:
        start, end = date.fromisoformat(first), date.fromisoformat(last)
    except (ValueError, TypeError):
        frappe.throw("请填写正确日期。")
    require(start <= end, "请核对有效期。")
    return start, end


def _visible(name, school=False):
    permission(isinstance(name, str) and name)
    schools, admin = access.view("prices", school)
    choices = {} if school else areas(schools, admin)
    row = frappe.get_doc(access.BULLETIN, name)
    card = _card(row, membership(schools), choices, frappe.session.user, admin)
    permission(card)
    if any(schools[co]["currency"] != row.currency for co in card["schools"]):
        card["scope_changed"] = True
        card["actions"] = [a for a in card["actions"] if a not in ("审核通过", "发布")]
    return row, card


def _history(action, note=""):
    return dict(action=action, at=str(now_datetime()), note=note, by=frappe.session.user)


def _check_conflict(doc):
    active = board._rows(
        access.BULLETIN,
        dict(
            area_code=doc.area_code,
            stage="已发布",
            valid_from=("<=", doc.valid_to),
            valid_to=(">=", doc.valid_from),
        ),
        "name prices",
    )
    codes = {r["code"] for r in json.loads(doc.prices)}
    for r in active:
        require(
            not codes.intersection(x["code"] for x in json.loads(r.prices)),
            "同一发布范围的有效期与已发布食材重叠，请先核对或撤销原版本。",
        )
    if doc.area_code.startswith("school-"):
        previous = prices.school_rates(json.loads(doc.recipients), doc.valid_from, doc.valid_to)
        require(not any(r.item_code in codes for r in previous), "该学校已有同期单校指导价，请先核对。")


@frappe.whitelist(methods=["GET"])
def template():
    schools, admin = access.view("prices", False)
    permission(areas(schools, admin))
    return files.workbook(prices.admin_items())


@frappe.whitelist(methods=["POST"])
def preview(encoded):
    schools, admin = access.view("prices", False)
    permission(areas(schools, admin))
    return files.parse(encoded, prices.admin_items())


@frappe.whitelist(methods=["POST"])
def submit(area, agency, reference, first, last, encoded, recipients, attachment="", kind=""):
    directory._locked()
    schools, admin = access.view("prices", False)
    permission(isinstance(area, str))
    scope = areas(schools, admin).get(area)
    permission(scope and scope["schools"])
    require(frappe.parse_json(recipients) == scope["schools"], "学校范围有变，请刷新并重新确认。")
    currencies = {schools[k]["currency"] for k in scope["schools"]}
    require(len(currencies) == 1 and all(currencies), "适用学校须使用同一本位币。")
    require(
        all(
            isinstance(t, str) and t.strip() and len(t) <= 120 and not any(c in t for c in "<>\n\r")
            for t in (agency, reference)
        ),
        "请填写发布单位及文件名称或文号，每项不超过 120 字。",
    )
    start, end = _period(first, last)
    items = files.parse(encoded, prices.admin_items())
    evidence = files.original(attachment, kind)
    doc = frappe.get_doc(
        dict(
            doctype=access.BULLETIN,
            area_code=area,
            agency=agency.strip(),
            reference_no=reference.strip(),
            valid_from=start,
            valid_to=end,
            stage="待审核",
            currency=currencies.pop(),
            prices=json.dumps(items, ensure_ascii=False),
            recipients=json.dumps(scope["schools"], ensure_ascii=False),
            evidence=evidence,
            file_kind=kind,
            history=json.dumps([_history("提交")], ensure_ascii=False),
        )
    )
    _check_conflict(doc)
    doc.insert(ignore_permissions=True)
    return doc.name


@frappe.whitelist(methods=["POST"])
def decide(name, version, action, note=""):
    directory._locked()
    row, card = _visible(name)
    permission(action in card["actions"])
    require(version == str(row.modified), "指导价已变更，请刷新。")
    require(
        isinstance(note, str) and len(note) <= 200 and (note.strip() or action not in ("驳回", "撤销")),
        "驳回、撤销须填写理由，最多 200 字。",
    )
    if action == "发布":
        permission(row.reviewer and row.reviewer != frappe.session.user and row.reviewer != row.owner)
        _check_conflict(row)
        files.validate(
            [(r["code"], r["title"], r["unit"], r["rate"]) for r in json.loads(row.prices)],
            prices.admin_items(),
        )
        row.published_at = now_datetime()
    elif action == "审核通过":
        row.reviewer = frappe.session.user
    elif action == "撤销":
        row.withdrawn_at = now_datetime()
    row.stage = STATES[action]
    row.history = json.dumps([*json.loads(row.history), _history(action, note.strip())], ensure_ascii=False)
    row.save(ignore_permissions=True)
    return row.stage


@frappe.whitelist(methods=["GET"])
def listing(start=None, end=None, school=0):
    local = bool(cint(school))
    schools, admin = access.view("prices", local)
    first, last = board._period(start, end, getdate())
    paths = membership(schools)
    choices = {} if local else areas(schools, admin)
    published = []
    codes = {a for scope in paths.values() for a in scope}
    if admin or codes:
        filters = dict(valid_from=("<=", last), valid_to=(">=", first))
        if not admin:
            filters["area_code"] = board._inside(codes)
        rows = board._rows(access.BULLETIN, filters, FIELDS)
        for r in rows:
            card = _card(r, paths, choices, frappe.session.user, admin)
            if card:
                published.append(card)
    legacy = prices.school_rates(schools, first, last)
    names = prices._indexed("Item", {r.item_code for r in legacy}, "item_name")
    return dict(
        admin=admin,
        schools=list(schools.values()),
        areas=list(choices.values()),
        start=str(first),
        end=str(last),
        today=str(getdate()),
        rows=sorted(published, key=lambda r: r["version"], reverse=True),
        legacy=[
            dict(r, title=names[r.item_code].item_name if r.item_code in names else r.item_code) for r in legacy
        ],
    )


@frappe.whitelist(methods=["GET"])
def detail(name, school=0):
    row, card = _visible(name, bool(cint(school)))
    return dict(
        **card,
        prices=json.loads(row.prices),
        history=[
            dict(
                action=r["action"],
                at=r["at"],
                note=r["note"] if card["actions"] or row.owner == frappe.session.user else "",
            )
            for r in json.loads(row.history)
        ],
    )


@frappe.whitelist(methods=["POST"])
def download(name, school=0):
    row, card = _visible(name, bool(cint(school)))
    require(card["kind"] and row.evidence, "无原件。")
    return dict(kind=card["kind"], content=row.evidence)


def regional_rates(companies, first, last):
    if not companies or not frappe.db.table_exists(access.BULLETIN):
        return []
    paths = membership(companies)
    codes = {a for scope in paths.values() for a in scope}
    if not codes:
        return []
    rows = board._rows(
        access.BULLETIN,
        dict(area_code=board._inside(codes), stage="已发布", valid_from=("<=", last), valid_to=(">=", first)),
        "name agency reference_no area_code recipients valid_from valid_to currency prices",
    )
    result = []
    for row in rows:
        for co in _targeted(row, paths):
            for i in json.loads(row.prices):
                result.append(
                    frappe._dict(
                        company=co,
                        priority=paths[co][row.area_code],
                        currency=row.currency,
                        item_code=i["code"],
                        stock_uom=i["unit"],
                        unit_rate=i["rate"],
                        valid_from=row.valid_from,
                        valid_to=row.valid_to,
                        authority=row.agency + " · " + row.reference_no,
                        bulletin=row.name,
                    )
                )
    return result
