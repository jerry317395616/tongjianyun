"""School-scoped price sheets. Only fully authorized users can act on a shared sheet."""

from datetime import timedelta
import json

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.ingredient_library import MARKER
from tongjianyun.tongjianyun_supervision import (
    diet_files,
    diet_guidance,
    directory,
    geography,
    meal_prices,
    pricing_rules as rules,
    regional_board as board,
    supply_pricing,
)

HEADER = (*diet_files.HEADER[:3], "定价单价（未税）")
OPEN = ("待审核", "已审核", "已发布")
FIELDS = "name owner mode stage valid_from valid_to stop_before recipients prices reason currency reviewer modified"
NEXT = {"审核通过": "已审核", "驳回": "已驳回", "撤回": "已撤回", "发布": "已发布"}


def scope():
    role, allowed = board._scope()
    rows, _ = directory._records(role, allowed)
    access = {
        r["company"]: r
        for r in rows
        if r["company"] and not r["disabled"] and "pricing" in r["rights"]
    }
    permission(
        access or role in directory.ADMIN, "请先取得对应学校的食材定价查看权限。"
    )
    locations = geography.locations(access)
    schools = {}
    if access:
        for co in board._rows(
            "Company",
            dict(name=board._inside(access), is_group=0),
            "name default_currency",
        ):
            row = access[co.name]
            rights = row["rights"]
            schools[co.name] = dict(
                id=co.name,
                title=row["school_name"],
                currency=co.default_currency,
                area=row["area_label"],
                areas=locations.get(co.name, {}).get("codes", []),
                write="pricing_write" in rights,
                review="pricing_review" in rights,
                orders="orders" in rights,
                guidance="meal_cost" in rights,
                supply="rates" in rights,
            )
    return schools


def catalog():
    return [
        dict(
            code=r.name,
            title=r.item_name,
            unit=r.stock_uom,
            category=r.item_group or "未分类",
        )
        for r in board._rows(
            "Item", {MARKER: 1, "disabled": 0}, "name item_name stock_uom item_group"
        )
    ]


def available_catalog(schools):
    from tongjianyun.tongjianyun_supervision.food_scope import unavailable

    if not schools:
        return []
    excluded = unavailable(schools)
    return [
        r
        for r in catalog()
        if any(r["code"] not in excluded.get(co, ()) for co in schools)
    ]


def _validate(rows):
    require(
        isinstance(rows, list)
        and 0 < len(rows) <= diet_files.MAX_ROWS
        and all(
            isinstance(r, dict)
            and all(
                isinstance(r.get(k), str) and r[k].strip()
                for k in ("code", "title", "unit", "rate")
            )
            for r in rows
        ),
        "请核对食材和价格，最多 3000 行。",
    )
    return diet_files.validate(
        [(r["code"], r["title"], r["unit"], r["rate"]) for r in rows], catalog()
    )


def _conflicts(companies, items, first, last, exclude=None):
    codes = {r["code"] for r in items}
    for row in rules.sheets(first, last, OPEN, lock=True):
        if row.name == exclude or not companies.intersection(
            json.loads(row.recipients)
        ):
            continue
        require(
            not codes.intersection(i["code"] for i in json.loads(row.prices)),
            "所选学校已有同期定价或待审申请，请调整有效期，或先在定价台账停用原定价。",
        )


def _state(row, day):
    if row.stage != "已发布":
        return row.stage
    if row.stop_before and (
        getdate(row.stop_before) <= day or rules.end(row) < getdate(row.valid_from)
    ):
        return "已停用"
    if rules.end(row) < day:
        return "已到期"
    if getdate(row.valid_from) > day:
        return "待生效"
    return "生效中"


def _actions(row, companies, schools, user, day):
    if not companies or not companies.issubset(schools):
        return []
    can_write = all(schools[k]["write"] for k in companies)
    owner = row.owner == user
    actions = []
    if (
        row.stage == "待审核"
        and not owner
        and all(schools[k]["review"] for k in companies)
    ):
        if day <= getdate(row.valid_from):
            actions.append("审核通过")
        actions.append("驳回")
    if can_write and row.stage in OPEN[:2] and owner:
        if (
            row.stage == "已审核"
            and row.reviewer
            and row.reviewer != user
            and day <= getdate(row.valid_from)
        ):
            actions.append("发布")
        actions.append("撤回")
    if can_write and _state(row, day) in ("生效中", "待生效") and not row.stop_before:
        actions.append("停用")
    return actions


def _card(row, schools, day):
    targets = set(json.loads(row.recipients))
    visible = sorted(targets.intersection(schools))
    if not visible:
        return None
    whole = len(targets) == len(visible)
    if not whole and row.stage != "已发布":
        return None
    return dict(
        id=row.name,
        mode=row.mode,
        currency=row.currency,
        state=_state(row, day),
        stage=row.stage,
        start=str(row.valid_from),
        end=str(rules.end(row)),
        stop=str(row.stop_before or ""),
        schools=visible,
        items=json.loads(row.prices),
        reason=row.reason if whole else "",
        version=str(row.modified),
        actions=_actions(row, targets, schools, frappe.session.user, day),
        history=json.loads(row.history) if whole else [],
        partial=not whole,
    )


def _exceptions(schools, first, last):
    allowed = [co for co, sch in schools.items() if sch["orders"]]
    if not allowed:
        return []
    snapshots = board._rows(
        rules.SNAPSHOT,
        dict(
            company=board._inside(allowed), transaction_date=["between", [first, last]]
        ),
        "company purchase_order entries",
    )
    if not snapshots:
        return []
    active = {
        (r.company, r.name)
        for r in board._rows(
            "Purchase Order",
            dict(
                company=board._inside(allowed),
                docstatus=1,
                name=board._inside({r.purchase_order for r in snapshots}),
            ),
            "company name",
        )
    }
    return [
        dict(e, school=row.company, order=row.purchase_order)
        for row in snapshots
        if (row.company, row.purchase_order) in active
        for e in json.loads(row.entries)
        if e["status"] != "符合"
    ]


@frappe.whitelist(methods=["GET"])
def dashboard(first=None, last=None):
    schools = scope()
    day = getdate()
    start, end = (
        diet_guidance._period(first, last)
        if first or last
        else (day.replace(day=1), day)
    )
    require((end - start).days <= 366, "请在一年内查询采购执行记录。")
    records = board._rows(rules.SHEET, {}, FIELDS + " history") if schools else []
    cards = [card for r in records if (card := _card(r, schools, day))]
    codes = {code for school in schools.values() for code in school["areas"]}
    areas = [
        dict(id=k, title=v["label"])
        for k, v in geography.paths().items()
        if k in codes and not v["disabled"]
    ]
    return dict(
        today=str(day),
        first=str(start),
        last=str(end),
        schools=list(schools.values()),
        areas=areas,
        catalog=available_catalog(schools),
        sheets=cards[::-1],
        exceptions=_exceptions(schools, start, end),
    )


@frappe.whitelist(methods=["GET"])
def reference(company, day):
    school = scope().get(company)
    permission(school)
    day, _ = diet_guidance._period(day, day)
    result = {}
    if school["guidance"]:
        for g in meal_prices.guides([company], day, day):
            if g.company == company and g.currency == school["currency"]:
                entry = result.setdefault(g.item_code, {})
                priority = g.get("priority") or 3
                if priority > entry.get("priority", 0):
                    entry.update(
                        priority=priority, guide=str(g.unit_rate), unit=g.stock_uom
                    )
                elif priority == entry["priority"] and (
                    str(g.unit_rate),
                    g.stock_uom,
                ) != (entry["guide"], entry["unit"]):
                    entry["guide"] = "价格冲突"
    if school["supply"]:
        for (code, unit), rows in supply_pricing.candidates(
            company, school["currency"], day, day
        ).items():
            offer = supply_pricing.select(rows, day)
            if offer:
                result.setdefault(code, {}).update(
                    supply=str(offer.unit_rate), supply_unit=unit
                )
    return result


@frappe.whitelist(methods=["POST"])
def spreadsheet(encoded=None):
    allowed = [co for co, s in scope().items() if s["write"]]
    permission(allowed)
    items = available_catalog(allowed)
    if encoded is None:
        return diet_files.workbook(items, HEADER, "食材定价")
    return diet_files.parse(encoded, items, HEADER)


@frappe.whitelist(methods=["POST"])
def submit(data):
    directory._locked()
    schools = scope()
    data = directory._object(data)
    companies = data.get("schools")
    require(
        isinstance(companies, list)
        and companies
        and all(isinstance(c, str) for c in companies)
        and len(set(companies)) == len(companies),
        "请选择适用学校。",
    )
    permission(all(co in schools and schools[co]["write"] for co in companies))
    currencies = {schools[co]["currency"] for co in companies}
    require(len(currencies) == 1 and all(currencies), "适用学校本位币必须一致。")
    mode, reason = data.get("mode", rules.GUIDE), data.get("reason")
    require(
        mode in rules.MODES
        and isinstance(reason, str)
        and 0 < len(reason.strip()) <= 300,
        "请选择定价方式并填写定价说明，最多 300 字。",
    )
    first, last = diet_guidance._period(data.get("start"), data.get("end"))
    require(first >= getdate(), "不得追溯定价，请从今天或以后生效。")
    items = _validate(data.get("items"))
    from tongjianyun.tongjianyun_supervision.food_scope import require_available

    require_available(companies, [r["code"] for r in items])
    _conflicts(set(companies), items, first, last)
    doc = frappe.get_doc(
        dict(
            doctype=rules.SHEET,
            stage="待审核",
            mode=mode,
            currency=currencies.pop(),
            reason=reason.strip(),
            valid_from=first,
            valid_to=last,
            recipients=json.dumps(sorted(companies), ensure_ascii=False),
            prices=json.dumps(items, ensure_ascii=False),
            history=json.dumps([diet_guidance._history("提交")], ensure_ascii=False),
        )
    )
    doc.insert(ignore_permissions=True)
    return doc.name


@frappe.whitelist(methods=["POST"])
def decide(name, version, action, note=""):
    directory._locked()
    schools, day = scope(), getdate()
    permission(isinstance(name, str) and name and len(name) <= 140)
    doc = frappe.get_doc(rules.SHEET, name, for_update=True)
    targets = set(json.loads(doc.recipients))
    permission(action in _actions(doc, targets, schools, frappe.session.user, day))
    require(str(doc.modified) == version, "定价已变更，请刷新。")
    require(
        isinstance(note, str)
        and len(note) <= 300
        and (note.strip() or action not in ("驳回", "停用")),
        "驳回、停用须说明原因，最多 300 字。",
    )
    if action in ("审核通过", "发布"):
        require(
            all(schools[co]["currency"] == doc.currency for co in targets),
            "适用学校币种变更，请重新申请。",
        )
        items = _validate(json.loads(doc.prices))
        from tongjianyun.tongjianyun_supervision.food_scope import require_available

        require_available(targets, [r["code"] for r in items])
        _conflicts(
            targets, items, getdate(doc.valid_from), getdate(doc.valid_to), doc.name
        )
    if action == "审核通过":
        doc.reviewer = frappe.session.user
    if action == "停用":
        # Keep already observed business days immutable.
        doc.stop_before = (
            day + timedelta(days=1)
            if getdate(doc.valid_from) <= day
            else getdate(doc.valid_from)
        )
    else:
        doc.stage = NEXT[action]
    doc.history = json.dumps(
        [*json.loads(doc.history), diet_guidance._history(action, note.strip())],
        ensure_ascii=False,
    )
    doc.save(ignore_permissions=True)
    return doc.name
