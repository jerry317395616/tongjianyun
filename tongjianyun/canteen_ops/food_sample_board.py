"""Daily food samples, retention deadlines and accountable disposal."""

from datetime import timedelta

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import get_datetime, getdate, now_datetime

from tongjianyun.canteen_ops.common import (
    CANTEEN,
    DAY,
    SAMPLE,
    WEEK,
    active_policy,
    linked,
    records,
    require,
)
from tongjianyun.canteen_ops.desk_labels import lookup_labels
from tongjianyun.canteen_ops.kitchen_day_board import canteen_for
from tongjianyun.canteen_ops.meal_operations import DELIVERY as EXTERNAL, meal_dishes
from tongjianyun.canteen_ops.safety import dispose_sample, sample_scope_dishes

FIELDS = [
    "name",
    "docstatus",
    "company",
    "canteen",
    "meal_day",
    "external_handover",
    "meal_date",
    "meal_type",
    "dish",
    "external_dish",
    "photo",
    "weight",
    "storage_location",
    "sampled_at",
    "dispose_after",
    "disposed_at",
    "operator",
    "disposal_note",
]


def retention(row, now):
    if row.docstatus == 2:
        return "已取消", None
    if not row.docstatus:
        return "草稿", None
    if row.disposed_at:
        return "已处置", None
    if not row.dispose_after:
        return "待核对", None
    seconds = (get_datetime(row.dispose_after) - now).total_seconds()
    return ("待处置" if seconds <= 0 else "留样中"), seconds


def due_filters(now, soon):
    filters = [
        [SAMPLE, "docstatus", "=", 1],
        [SAMPLE, "disposed_at", "is", "not set"],
        [SAMPLE, "dispose_after", "is", "set"],
    ]
    if soon:
        return [
            *filters,
            [SAMPLE, "dispose_after", ">", now],
            [SAMPLE, "dispose_after", "<=", now + timedelta(days=1)],
        ]
    return [*filters, [SAMPLE, "dispose_after", "<=", now]]


def visible_filters(filters):
    native = frappe.parse_json(filters) or []
    permitted = set(get_permitted_fields(SAMPLE)) | {
        "name",
        "docstatus",
        "creation",
        "owner",
        "modified",
    }
    require(
        isinstance(native, list)
        and all(
            isinstance(f, list)
            and len(f) in (4, 5)
            and f[0] == SAMPLE
            and f[1] in permitted
            for f in native
        ),
        "请选择食品留样的筛选条件。",
    )
    return [f[:4] for f in native]


def required_dishes(day, filters, sources=None):
    # This queue is determined by the confirmed service and the applicable canteen rule.
    if not frappe.has_permission(CANTEEN, "read"):
        return None
    site_filters = [
        [CANTEEN, "name" if key == "canteen" else key, op, value]
        for _, key, op, value in filters
        if key in ("canteen", "company")
    ]
    sites = {s.name for s in records(CANTEEN, site_filters)}
    if not sites:
        return []
    enabled = {}

    def required(site):
        if site not in sites:
            return False
        if site not in enabled:
            policy = active_policy(site, day, required=False)
            enabled[site] = bool(policy and policy.sample_required)
        return enabled[site]

    def matches(**context):
        return all(context.get(key) == value for _, key, op, value in filters
                   if key in ("meal_day", "external_handover", "meal_type") and op == "=" and value)

    result = []
    if frappe.has_permission(DAY, "read") and frappe.has_permission(WEEK, "read"):
        for ref in records(DAY, {"meal_date": day, "docstatus": ["<", 2]}):
            source = linked(DAY, ref.name)
            if not frappe.has_permission(WEEK, "read", doc=source.meal_week):
                continue
            week = linked(WEEK, source.meal_week)
            site = canteen_for(week)
            if week.docstatus != 1 or site not in sites:
                continue
            for meal in source.meals:
                if not matches(meal_day=source.name, meal_type=meal.meal_type):
                    continue
                if sources is not None and (meal.actual_headcount or meal.planned_headcount):
                    sources.append(frappe._dict(company=source.company, canteen=site, meal_day=source.name,
                        meal_type=meal.meal_type, confirmed=bool(meal.actual_confirmed and meal.actual_headcount)))
                if not meal.actual_confirmed or not meal.actual_headcount or not required(site):
                    continue
                for dish in sorted(sample_scope_dishes(source, week, meal.meal_type)):
                    result.append(
                        frappe._dict(
                            company=source.company,
                            canteen=site,
                            meal_day=source.name,
                            meal_type=meal.meal_type,
                            dish=dish,
                        )
                    )
    if frappe.has_permission(EXTERNAL, "read"):
        for ref in records(
            EXTERNAL,
            {
                "service_date": day,
                "docstatus": 1,
                "result": "接收",
                "canteen": ["in", list(sites)],
            },
        ):
            source = linked(EXTERNAL, ref.name)
            if not matches(external_handover=source.name, meal_type=source.meal_type):
                continue
            if sources is not None:
                sources.append(frappe._dict(company=source.company, canteen=source.canteen,
                    external_handover=source.name, meal_type=source.meal_type, confirmed=True))
            if required(source.canteen):
                for dish in sorted(filter(None, meal_dishes(source))):
                    result.append(
                        frappe._dict(
                            company=source.company,
                            canteen=source.canteen,
                            external_handover=source.name,
                            meal_type=source.meal_type,
                            external_dish=dish,
                        )
                    )
    return result


def recipe_cards(dishes):
    if not dishes or not frappe.has_permission("BOM", "read"):
        return {}
    cards = records(
        "BOM", {"name": ["in", list(dishes)]}, ["name", "item", "item_name", "image"]
    )
    missing = {card.item for card in cards if card.item and not card.image}
    if missing and frappe.has_permission("Item", "read"):
        items = {
            i.name: i
            for i in records("Item", {"name": ["in", list(missing)]}, ["name", "image"])
        }
        for card in cards:
            if not card.image and card.item in items:
                card.image = items[card.item].image
    return {card.name: card for card in cards}


def sample_key(row):
    return (
        row.meal_day or row.external_handover,
        row.meal_type,
        row.dish or row.external_dish,
    )


@frappe.whitelist()
def board(day=None, scope="date", filters=None):
    frappe.has_permission(SAMPLE, "read", throw=True)
    require(scope in ("date", "due", "soon"), "请选择有效的留样范围。")
    native = visible_filters(filters)
    now = now_datetime()
    if not day and any(
        f[1] in ("name", "meal_date", "meal_day", "external_handover") for f in native
    ):
        latest = frappe.get_list(
            SAMPLE,
            filters=native,
            fields=["meal_date"],
            order_by="meal_date desc",
            page_length=1,
        )
        day = latest[0].meal_date if latest else None
    selected = getdate(day) if day else now.date()
    deadlines = {key: due_filters(now, key == "soon") for key in ("due", "soon")}
    daily = [[SAMPLE, "meal_date", "=", selected]]
    if not any(f[1] == "docstatus" for f in native):
        daily.append([SAMPLE, "docstatus", "<", 2])
    rows = records(
        SAMPLE,
        [*native, *deadlines.get(scope, daily)],
        FIELDS,
        order_by="dispose_after asc, name asc",
    )
    totals = {
        key: records(
            SAMPLE, [*native, *conditions], [{"COUNT": "name", "as": "total"}]
        )[0].total
        for key, conditions in deadlines.items()
    }
    sources = []
    requirements = required_dishes(selected, native, sources)
    if requirements:
        # A list filter must not turn a previously submitted sample into a missing sample.
        done = records(
            SAMPLE,
            {"meal_date": selected, "docstatus": ["<", 2]},
            [
                "name",
                "docstatus",
                "meal_day",
                "external_handover",
                "dish",
                "external_dish",
                "meal_type",
            ],
        )
        matched = {sample_key(r): r for r in sorted(done, key=lambda x: x.docstatus)}
        for r in requirements:
            match = matched.get(sample_key(r))
            r.record = match.name if match else None
            r.submitted = bool(match and match.docstatus == 1)
    cards = recipe_cards({r.dish for r in [*rows, *(requirements or [])] if r.dish})
    labels = lookup_labels(
        {
            CANTEEN: {r.canteen for r in [*rows, *(requirements or []), *sources] if r.canteen},
        }
    )
    for row in [*rows, *(requirements or [])]:
        card = cards.get(row.dish) or frappe._dict()
        row.dish_image = card.image
        row.title = row.external_dish or card.item_name or row.dish or row.name
        row.site = labels.get(CANTEEN, {}).get(row.canteen) or row.canteen
    for source in sources:
        source.site = labels.get(CANTEEN, {}).get(source.canteen) or source.canteen
    for row in rows:
        row.state, row.seconds = retention(row, now)
    return dict(
        day=str(selected),
        today=str(now.date()),
        rows=rows,
        totals=totals,
        required=requirements,
        sources=sources,
        create=frappe.has_permission(SAMPLE, "create"),
        write=frappe.has_permission(SAMPLE, "write"),
        printable=frappe.has_permission(SAMPLE, "print"),
        exportable=frappe.has_permission(SAMPLE, "export"),
    )


@frappe.whitelist()
def detail(name):
    doc = linked(SAMPLE, name)
    fields = set(get_permitted_fields(SAMPLE))
    data = frappe._dict(
        {key: doc.get(key) for key in FIELDS + ["remarks"] if key in fields}
    )
    data.update(
        name=doc.name, creation=doc.creation, owner=doc.owner, docstatus=doc.docstatus
    )
    data.state, data.seconds = retention(data, now_datetime())
    labels = lookup_labels(
        {
            "User": [u for u in [doc.owner, data.operator] if u],
            CANTEEN: [data.canteen] if data.canteen else [],
        }
    )
    card = recipe_cards({data.dish}).get(data.dish) if data.dish else None
    data.dish_image = card.image if card else None
    data.title = (
        data.external_dish
        or (card.item_name if card else None)
        or data.dish
        or doc.name
    )
    data.site = labels.get(CANTEEN, {}).get(data.canteen) or data.canteen
    data.creator = labels.get("User", {}).get(doc.owner) or doc.owner
    data.person = labels.get("User", {}).get(data.operator) or data.operator
    data.hours = (
        (
            get_datetime(data.dispose_after) - get_datetime(data.sampled_at)
        ).total_seconds()
        / 3600
        if data.dispose_after and data.sampled_at
        else None
    )
    data.editable = doc.docstatus == 0 and doc.has_permission("write")
    data.disposable = data.state == "待处置" and doc.has_permission("write")
    data.printable = doc.docstatus == 1 and doc.has_permission("print")
    photos = [data.photo] if data.photo else []
    if frappe.has_permission("File", "read"):
        files = records(
            "File",
            {"attached_to_doctype": SAMPLE, "attached_to_name": doc.name},
            ["file_url", "file_type"],
        )
        photos.extend(
            f.file_url
            for f in files
            if (f.file_type or "").lower()
            in {"image", "png", "jpg", "jpeg", "webp", "gif", "avif"}
        )
    data.photos = list(dict.fromkeys(photos))
    return data


@frappe.whitelist(methods=["POST"])
def dispose(names, reason):
    names = frappe.parse_json(names)
    require(
        isinstance(names, list)
        and 0 < len(names) <= 50
        and all(isinstance(n, str) and n for n in names),
        "每次可处置 1 至 50 条留样。",
    )
    require(isinstance(reason, str) and reason.strip(), "请填写实际处置说明。")
    # The request transaction and a consistent lock order keep multi-sample disposal atomic.
    return [dispose_sample(name, reason) for name in sorted(set(names))]
