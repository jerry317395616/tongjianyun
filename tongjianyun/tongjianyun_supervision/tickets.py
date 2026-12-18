"""School-scoped evidence ledger and read-only receipt compliance analysis."""

import csv
import io
from collections import Counter

import frappe
from frappe.utils import cint, getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    receipts,
    ticket_checks as checks,
    order_history as orders,
    regional_board as board,
    meal_prices,
)

STATES = ("缺失", "异常", "待核对", "已满足", "已登记", "即将到期", "已过期")


def _filters(filters):
    raw = frappe.parse_json(filters) if isinstance(filters, str) else ({} if filters is None else filters)
    c.require(isinstance(raw, dict), "请核对票证筛选条件。")
    q, schools, sites, targets = receipts._scope({**raw, "stage": ""}, "tickets")
    for key in ("kind", "number", "state", "enterprise"):
        value = raw.get(key, "")
        c.require(isinstance(value, str) and len(value) <= 160, "请核对票证筛选条件。")
        q[key] = value.strip()
    c.require(not q.kind or q.kind in (*checks.TYPES, "规则待核对"), "无效票证类型。")
    c.require(not q.state or q.state in STATES, "无效票证状态。")
    q.posted_only = True
    return q, schools, sites, targets


def _evaluate(doc, school, sites, rules, today):
    groups = {i.item_code: i.group for i in doc.lines}
    events = doc.receiving or [dict(lines=[])]
    for ev in events:
        site = ev.get("site")
        if not site:
            names = {line.site for line in doc.lines}
            site = next(iter(names)) if len(names) == 1 else None
        location = sites.get(site)
        for entry in checks.inspect(doc, ev, rules, groups, today):
            entry.update(
                receipt=doc.name,
                day=doc.posting_date,
                company=doc.company,
                school=school["title"],
                site=site,
                canteen=location[0].canteen_name if location else "食堂待核对",
                vendor=doc.supplier,
                supplier=doc.supplier_name or doc.supplier,
                delivery=ev.get("delivery"),
                inspection=ev.get("name"),
                arrived=ev.get("arrived"),
                order=ev.get("order"),
                available=bool(entry["_file"].get("file")),
            )
            yield entry


def _records(q, schools, sites, today):
    rules = checks.Rules(schools, sites)
    for doc in receipts._batches(q, schools, sites):
        if q.enterprise and doc.supplier != q.enterprise:
            continue
        for r in _evaluate(doc, schools[doc.company], sites, rules, today):
            if q.site and q.site != r["site"] or q.kind and r["kind"] != q.kind:
                continue
            if not orders._has(q.number, r["number"]):
                continue
            if (
                q.item
                and not any(orders._has(q.item, i["title"], i["code"]) for i in r["lines"])
                and not orders._has(q.item, r["code"])
            ):
                continue
            yield r


def _summary(r):
    keys = (
        "id",
        "kind",
        "receipt",
        "day",
        "company",
        "school",
        "canteen",
        "supplier",
        "number",
        "lot",
        "code",
        "source",
        "until",
        "expiry",
        "state",
        "issues",
        "required",
        "met",
        "actual",
        "available",
        "delivery",
        "inspection",
        "added",
    )
    return {
        **{k: r[k] for k in keys},
        "ingredients": list(dict.fromkeys(line["title"] for line in r["lines"])),
    }


def _stats():
    return dict(count=0, photos=0, required=0, met=0, missing=0, alerts=0, soon=0, expired=0, unknown=0)


def _include(stats, r):
    stats["count"] += int(r["actual"] and not r["photo"])
    stats["photos"] += int(r["photo"] and r["actual"])
    stats["required"] += r["required"]
    stats["met"] += r["met"]
    stats["missing"] += int(r["missing"])
    stats["alerts"] += int(r["state"] == "异常")
    stats["unknown"] += int(r["state"] == "待核对")
    stats["soon"] += int(r["expiry"] == "即将到期")
    stats["expired"] += int(r["expiry"] == "已过期")


def _finish(stats):
    stats["rate"] = round(100 * stats["met"] / stats["required"], 2) if stats["required"] else None
    return stats


def _group(groups, key, title, r):
    stats = groups.setdefault(key, dict(id=key, title=title, **_stats()))
    _include(stats, r)


@frappe.whitelist(methods=["GET"])
def listing(filters=None, page=1, size=20):
    q, schools, sites, targets = _filters(filters)
    size = cint(size)
    c.require(size in (10, 20, 50, 100), "请核对分页大小。")
    today = getdate()
    stats = _stats()
    school_totals = {}
    vendors = {}
    counts = Counter()
    rows = []
    for r in _records(q, targets, sites, today):
        _include(stats, r)
        _group(school_totals, r["company"], r["school"], r)
        _group(vendors, r["vendor"], r["supplier"], r)
        counts[r["state"]] += 1
        if r["expiry"] in STATES:
            counts[r["expiry"]] += 1
        if not q.state or q.state in (r["state"], r["expiry"]):
            rows.append(_summary(r))
    page = max(1, min(cint(page), (len(rows) + size - 1) // size))

    def grouped(groups):
        return sorted(
            [_finish(g) for g in groups.values()], key=lambda g: (-g["missing"], -g["alerts"], g["title"])
        )

    return dict(
        schools=list(schools.values()),
        sites=[dict(id=k, title=s.canteen_name or k, company=s.company) for k, (s, _) in sites.items()],
        school_totals=grouped(school_totals),
        vendor_totals=grouped(vendors),
        stats=_finish(stats),
        counts=dict(counts),
        states=STATES,
        kinds=[*checks.TYPES, "规则待核对"],
        page=page,
        total=len(rows),
        today=str(today),
        rows=rows[(page - 1) * size : page * size],
        can_export=receipts._all(targets, "export"),
    )


def _history(row):
    item = row["_file"]
    ev = row["_event"]
    entries = []
    if item and (item.get("added_by") or item.get("added_at")):
        entries.append(dict(when=item.get("added_at"), who=item.get("added_by"), op="上传材料"))
    if ev.get("checked"):
        if item and not row["photo"]:
            # The source records a checked whole-batch note or item-level verification,
            # not a timestamp for each individual document. Do not invent one.
            if ev.get("verified_note") and ev.get("verified_note") == item.get("ticket"):
                entries.append(
                    dict(when=ev["checked"], person=ev.get("inspector"), op="整批送货单已核对（验收时）")
                )
            elif any(
                i.get("verified")
                and any(
                    (i["code"], i["lot"], i["trace"]) == (line["code"], line["lot"], line["trace"])
                    for line in row["lines"]
                )
                for i in ev["lines"]
            ):
                entries.append(
                    dict(when=ev["checked"], person=ev.get("inspector"), op="关联食材行票证已核对（验收时）")
                )
        entries.append(
            dict(when=ev["checked"], person=ev.get("reviewer") or ev.get("inspector"), op="验收复核")
        )
    if item.get("file"):
        history = board._rows(
            directory.EVENT,
            dict(
                company=row["company"],
                target=row["receipt"],
                event_type=board._inside(["入库监管·查看原件", "入库票证·预览", "入库票证·下载"]),
                summary=item["file"],
            ),
            "creation operator event_type",
        )
        entries.extend(dict(when=h.creation, who=h.operator, op=h.event_type) for h in history)
    users = meal_prices._indexed("User", {e["who"] for e in entries if e.get("who")}, "full_name")
    for entry in entries:
        user = entry.pop("who", None)
        if user in users:
            entry["person"] = users[user].full_name
    return sorted(entries, key=lambda e: str(e["when"] or ""), reverse=True)


@frappe.whitelist(methods=["GET"])
def detail(name, key):
    c.permission(isinstance(key, str) and len(key) == 64)
    doc, school, sites = receipts._one(name, "tickets")
    rules = checks.Rules([doc.company], sites)
    record = next((r for r in _evaluate(doc, school, sites, rules, getdate()) if r["id"] == key), None)
    c.permission(record, "该票证已变更或无法访问，请刷新。")
    r = record
    result = _summary(r)
    result.update(
        lines=r["lines"],
        basis=r["basis"],
        arrived=r["arrived"],
        policy=r["policy"],
        order=r["order"],
        inspector=r["_event"].get("inspector"),
        reviewer=r["_event"].get("reviewer"),
        checked=r["_event"].get("checked"),
        history=_history(r),
        can_order=school["orders"],
        can_receipt=school["receipts"],
        file=r["_file"].get("file") if school["proof"] else None,
        download=school["download"],
    )
    return result


@frappe.whitelist(methods=["POST"])
def download(filters=None):
    q, _, sites, targets = _filters(filters)
    c.permission(receipts._all(targets, "export"), "请先选择有票证导出权限的学校。")
    output = io.StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "学校",
            "食堂",
            "供应商",
            "入库单号",
            "入库日期",
            "配送批次",
            "验收单",
            "记录性质",
            "票证类型",
            "票证编号",
            "关联食材",
            "批号",
            "有效期至",
            "当前有效期",
            "核对结果",
            "异常说明",
            "应提供项",
            "满足项",
        ]
    )
    count = 0
    for r in _records(q, targets, sites, getdate()):
        if q.state and q.state not in (r["state"], r["expiry"]):
            continue
        count += 1
        c.require(count <= 50000 and output.tell() < 16000000, "请按学校或入库日期分批导出。")
        values = [r[k] for k in ("school", "canteen", "supplier", "receipt", "day", "delivery", "inspection")]
        values.extend(
            [
                "已登记" if r["actual"] else "核对项",
                r["kind"],
                r["number"],
                "、".join(_summary(r)["ingredients"]),
                r["lot"] or "、".join(dict.fromkeys(i["lot"] or i["trace"] or "" for i in r["lines"])),
                r["until"],
                r["expiry"],
                r["state"],
                "、".join(r["issues"]),
                r["required"],
                r["met"],
            ]
        )
        writer.writerow([orders._safe(v) for v in values])
    return output.getvalue()
