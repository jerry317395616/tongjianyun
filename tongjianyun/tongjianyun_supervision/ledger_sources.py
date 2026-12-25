"""Project authorized source rows to a common register, without copying operational data."""

import json
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate
from tongjianyun import meal_adjustments, meal_ledger, weekly_menu_checks
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    order_history,
    regional_board as board,
    regional_funds,
    regional_expenses,
    school_ledgers as school,
)

GROUPS = {
    "safety": "食品安全",
    "inventory": "采购与库存",
    "meals": "营养与供餐",
    "workers": "人员健康",
    "finance": "财务收支",
}
CHECK = "Tongjianyun Meal Safety Check"
SAMPLE = "食品留样"
CLOSE = "供餐日结"
DAILY = "日管控"
EXPORT = {
    "orders": "order_export",
    "receipts": "receipt_export",
    "fund_detail": "fund_export",
    "expense_detail": "expense_export",
    "settle_detail": "settle_export",
}


def pair(label, value):
    return [label, str(value if value is not None and value != "" else "—")]


def collect(q, schools, sites, now, *, report_refs=None):
    """Only comparable, due service obligations enter the denominator."""
    data = {}
    notes = set()
    required = {}
    links = defaultdict(set)
    pending_close = defaultdict(set)
    if not sites:
        return [], []
    span = ("between", [q.start, q.end])
    scope = {"company": board._inside(schools), "canteen": board._inside(sites)}

    def rows(dt, field, fields, right="", submitted=True, stamp=False):
        companies = {k for k, v in schools.items() if not right or right in v["rights"]}
        if not companies:
            return []
        period = (
            ("between", [str(q.start) + " 00:00:00", str(q.end) + " 23:59:59.999999"])
            if stamp
            else span
        )
        filters = dict(scope, company=board._inside(companies), **{field: period})
        if submitted:
            filters["docstatus"] = 1
        return [
            r
            for r in board._rows(
                dt,
                filters,
                "name company canteen modified "
                + ("" if field == "creation" else "creation ")
                + field
                + " "
                + fields,
            )
            if r.company in companies
            and r.canteen in sites
            and sites[r.canteen][0].company == r.company
        ]

    def add(
        group,
        kind,
        r,
        day,
        summary,
        fields=(),
        *,
        slot="",
        duty=False,
        flags=(),
        photo=None,
        right="",
        version=None,
        relation="",
        source=None,
    ):
        when = str(day)[:10]
        site = r.canteen
        co = r.company
        if co not in schools or (
            site and (site not in sites or sites[site][0].company != co)
        ):
            return
        if site and q.site and site != q.site:
            return
        if not site and q.site:
            return
        rights = schools[co]["rights"]
        if right and right not in rights:
            return
        key = (site, when, kind, slot)
        unique = school.digest(co, *key, "" if duty else source or r.name)
        issues = [v for v in flags if v]
        if duty and getdate(r.get("reported_at") or r.creation) > getdate(day):
            issues.append("迟填")
        record = dict(
            id=unique,
            company=co,
            site=site,
            date=when,
            group=group,
            kind=kind,
            slot=slot,
            summary=summary,
            fields=list(fields),
            flags=issues,
            number=r.name,
            required=False,
            filled=True,
            relation=relation,
            photo=photo,
            version=str(version or r.get("modified") or ""),
            right=right,
            exportable="ledger_export" in rights
            and (not right or EXPORT.get(right) in rights),
            accountable=not right and bool(site),
        )
        if report_refs is not None:
            # More than one actual sample can discharge the same service-slot duty.
            report_refs.setdefault(unique, []).append(r.name)
        if duty and unique in data:
            last = data[unique]
            last["fields"].extend([pair("关联记录", r.name), *fields])
            last["flags"] = list(dict.fromkeys(last["flags"] + issues))
            last["summary"] += "、" + summary
            last["version"] += record["version"]
            last["photo"] = last["photo"] or photo
            return
        data[unique] = record

    since = getdate(frappe.db.get_value("DocType", school.DT, "creation"))

    def expect(site, day, slots, external=False):
        day = str(day)
        if not slots or not q.start <= getdate(day) <= min(q.end, now):
            return
        co = sites[site][0].company
        for kind in [
            DAILY,
            *([CLOSE] if not external else []),
            *(list(school.FORMS) if getdate(day) >= since and not external else []),
        ]:
            required[school.digest(co, site, day, kind, "", "")] = (
                co,
                site,
                day,
                kind,
                "",
            )
        for slot in slots:
            required[school.digest(co, site, day, SAMPLE, slot, "")] = (
                co,
                site,
                day,
                SAMPLE,
                slot,
            )

    days = defaultdict(list)
    for r in board._rows(
        c.DAY,
        dict(company=scope["company"], meal_date=span, docstatus=1),
        "name company meal_week meal_date execution_snapshot source_warehouse kitchen_warehouse creation modified",
    ):
        days[r.meal_week].append(r)
    # Unclosed service days still own their submitted samples after midnight.
    # These links discharge a sample duty only, never the day-close duty.
    drafts = defaultdict(list)
    last_service = min(q.end, now)
    if q.start <= last_service:
        for draft in board._rows(
            c.DAY, dict(company=scope["company"], meal_date=("between", [q.start, last_service]), docstatus=0),
            "name company meal_week meal_date source_warehouse kitchen_warehouse",
        ):
            drafts[draft.meal_week].append(draft)
    draft_ids = [d.name for group in drafts.values() for d in group]
    served = defaultdict(set)
    if draft_ids:
        for meal in board._rows(
            "Meal Kitchen Meal",
            dict(parenttype=c.DAY, parentfield="meals", parent=board._inside(draft_ids),
                 actual_confirmed=1, actual_headcount=(">", 0)),
            "parent meal_type",
        ):
            served[meal.parent].add(meal.meal_type)
    weeks = dict(
        company=scope["company"],
        week_start=("between", [q.start - timedelta(days=q.start.weekday()), q.end]),
        docstatus=1,
    )
    for r in board._rows(
        c.WEEK,
        weeks,
        "company name custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
    ):
        site = board._menu_site(r, sites)
        if (
            not site
            or (q.site and site != q.site)
            or sites[site][0].service_mode == "园外供餐"
        ):
            continue
        info = sites[site][0]
        week = frappe.get_doc(c.WEEK, r.name)
        try:
            meals = meal_adjustments._effective_meals_from_doc(week)
            plan = weekly_menu_checks._expected(
                week, {(str(m.meal_date), m.meal_type): m for m in meals}
            )
            frozen = meal_ledger._week_proof(week, effective_meals=meals)
        except (frappe.ValidationError, ValueError, KeyError, TypeError):
            notes.add(f"{r.name} 供餐依据待核对，未纳入应填。")
            continue
        for day, slots in plan.items():
            expect(site, day, slots)
        for d in drafts[r.name]:
            service_day = getdate(d.meal_date)
            if (d.company == r.company and d.source_warehouse == info.raw_warehouse
                    and d.kitchen_warehouse == info.kitchen_warehouse and q.start <= service_day <= last_service):
                for slot in served[d.name]:
                    if school.digest(r.company, site, str(service_day), SAMPLE, slot, "") in required:
                        pending_close[site, str(service_day), slot].add(d.name)
        for d in days[r.name]:
            if (
                d.company != r.company
                or d.source_warehouse != info.raw_warehouse
                or d.kitchen_warehouse != info.kitchen_warehouse
            ):
                continue
            proof = meal_ledger._day_proof(d, frozen)
            if not proof or (week.kitchen_reconciled and not frozen):
                notes.add(f"{d.name} 日结依据待核对。")
                continue
            d.canteen = site
            actual = proof["actual_meals"]
            add(
                "meals",
                CLOSE,
                d,
                d.meal_date,
                f"已日结 · {len(actual)} 餐",
                [
                    pair(m["meal_type"], str(m["actual_headcount"]) + " 人")
                    for m in actual
                ],
                duty=True,
                relation=r.name,
            )
            for m in actual:
                links[site, str(d.meal_date), m["meal_type"]].add(d.name)
    for r in rows(
        board.OUTSIDE, "service_date", "result served_at meal_type portions publication"
    ):
        accepted = r.result == "接收" and r.served_at
        if accepted and sites[r.canteen][0].service_mode == "园外供餐":
            expect(r.canteen, r.service_date, [r.meal_type], True)
            links[r.canteen, str(r.service_date), r.meal_type].add(r.name)
        add(
            "meals",
            "成品交接",
            r,
            r.service_date,
            f"{r.result} · {r.portions} 份",
            [pair("供餐时间", r.served_at)],
            slot=r.meal_type,
            flags=[] if accepted else ["拒收或未供餐"],
            relation=r.publication,
        )
    for r in rows(
        c.SAMPLE,
        "meal_date",
        "meal_day external_handover meal_type dish weight sampled_at storage_location photo dispose_after disposed_at",
    ):
        owner = r.meal_day or r.external_handover
        key = (r.canteen, str(r.meal_date), r.meal_type)
        provisional = bool(r.meal_day and owner in pending_close[key] and not links[key])
        linked = owner in links[key] or provisional
        add(
            "safety",
            SAMPLE,
            r,
            r.meal_date,
            str(r.dish),
            [
                pair("菜品", r.dish),
                pair("留样量", f"{r.weight} g"),
                pair("留样时间", r.sampled_at),
                pair("位置", r.storage_location),
                pair("处置时间", r.disposed_at),
            ],
            duty=linked,
            slot=r.meal_type,
            relation=owner,
            photo=(c.SAMPLE, r.name) if r.photo else None,
            flags=[
                not linked and "供餐关联待核对",
                not r.photo and "缺照片",
                r.dispose_after
                and not r.disposed_at
                and getdate(r.dispose_after) < now
                and "逾期未处置",
            ],
        )
        if provisional:
            uid = school.digest(r.company, *key[:2], SAMPLE, key[2], "")
            if uid in data:
                data[uid]["pending_close"] = True
    for r in rows(CHECK, "service_date", "period finding due_date"):
        add(
            "safety",
            r.period,
            r,
            r.service_date,
            "发现异常" if r.finding else "已检查",
            [pair("整改期限", r.due_date)],
            flags=[r.finding and "检查异常"],
            duty=r.period == DAILY,
            relation=r.finding,
        )
    for r in rows(
        school.DT,
        "service_date",
        "kind reported_at no_activity details exception evidence",
        submitted=False,
    ):
        if r.kind not in school.FORMS:
            continue
        detail = json.loads(r.details)
        lines = detail["entries"]
        fields = [pair("首次填报", r.reported_at), pair("最近修订", r.modified)]
        if r.no_activity:
            fields.append(pair("未发生说明", detail["reason"]))
        for i, line in enumerate(lines, 1):
            fields.extend(
                pair(f"{i} · {k}", v) for k, v in zip(school.FORMS[r.kind], line)
            )
        if r.exception:
            fields.append(pair("异常说明", r.exception))
        add(
            "safety",
            r.kind,
            r,
            r.service_date,
            "未发生 · 已说明" if r.no_activity else f"已登记 {len(lines)} 次",
            fields,
            flags=[
                r.exception and "填报异常",
                not r.no_activity and not r.evidence and "缺照片",
            ],
            duty=True,
            photo=(school.DT, r.name) if r.evidence else None,
        )
    for uid, (co, site, day, kind, slot) in required.items():
        if q.site and site != q.site:
            continue
        if uid not in data:
            late = getdate(day) < now
            data[uid] = dict(
                id=uid,
                company=co,
                site=site,
                date=day,
                kind=kind,
                group="meals" if kind == CLOSE else "safety",
                slot=slot,
                summary="未见有效记录",
                fields=[],
                number="",
                filled=False,
                photo=None,
                version="",
                relation="",
                flags=["缺报"] if late else [],
                exportable="ledger_export" in schools[co]["rights"],
                accountable=True,
                right="",
            )
        data[uid]["required"] = True

    for r in rows(
        c.COMPANION,
        "meal_date",
        "meal_type evaluation attended_at meal_day external_handover",
        right="companion",
    ):
        add(
            "meals",
            "陪餐登记",
            r,
            r.meal_date,
            r.evaluation or "已陪餐",
            [pair("时间", r.attended_at)],
            slot=r.meal_type,
            right="companion",
            flags=[r.evaluation and r.evaluation != "满意" and "需跟进"],
            relation=r.meal_day or r.external_handover,
        )
    for r in rows(
        "Tongjianyun Worker Check",
        "check_date",
        "period outcome",
        right="workers",
        submitted=False,
    ):
        add(
            "workers",
            r.period,
            r,
            r.check_date,
            r.outcome,
            right="workers",
            flags=[r.outcome == "异常" and "检查异常"],
        )
    for r in rows(
        c.TRAINING, "training_date", "topic result evidence", right="workers"
    ):
        add(
            "workers",
            "安全培训",
            r,
            r.training_date,
            r.result,
            [pair("培训主题", r.topic)],
            right="workers",
            flags=[r.result != "合格" and "待跟进", not r.evidence and "缺凭证"],
        )
    if report_refs is not None:
        return list(data.values()), sorted(notes)
    for r in rows(
        c.CREDENTIAL,
        "to_date",
        "credential_type employee from_date evidence",
        right="workers",
    ):
        if r.employee:
            add(
                "workers",
                "从业证件到期",
                r,
                r.to_date,
                r.credential_type,
                [pair("有效期起", r.from_date)],
                right="workers",
                flags=[not r.evidence and "缺凭证"],
            )
    for r in rows(
        "Tongjianyun Video Log",
        "creation",
        "event_kind result",
        right="video_audit",
        submitted=False,
        stamp=True,
    ):
        if r.result:
            add(
                "safety",
                "视频巡查",
                r,
                r.creation,
                r.result,
                right="video_audit",
                flags=[r.result == "发现异常" and "巡查异常"],
            )
    for r in rows(
        "Tongjianyun Video Alarm",
        "occurred_at",
        "alarm_type decision",
        right="alarms",
        submitted=False,
        stamp=True,
    ):
        add(
            "safety",
            "AI 报警",
            r,
            r.occurred_at,
            f"{r.alarm_type} · {r.decision}",
            right="alarms",
            flags=[r.decision == "待确认" and "待确认"],
        )
    eligible = {k: s for k, s in schools.items() if "orders" in s["rights"]}
    for r in order_history._headers(
        frappe._dict(start=q.start, end=q.end, site=q.site, order="", supplier=""),
        eligible,
        sites,
    ):
        if r.docstatus != 1:
            continue
        r.canteen = r.site or ""
        add(
            "inventory",
            "采购订单",
            r,
            r.transaction_date,
            r.supplier_name or r.supplier,
            [pair("订单状态", r.status), pair("预计到货", r.schedule_date)],
            relation=r.custom_meal_week,
            right="orders",
        )
    for r in rows(
        c.DELIVERY, "expected_on", "progress purchase_order supplier", right="orders"
    ):
        add(
            "inventory",
            "供应商配送",
            r,
            r.expected_on,
            r.progress,
            [pair("供应商", r.supplier)],
            right="orders",
            relation=r.purchase_order,
        )
    for r in rows(
        c.RECEIVING,
        "received_at",
        "delivery supplier photo purchase_receipt",
        right="receipts",
        stamp=True,
    ):
        add(
            "inventory",
            "验收入库",
            r,
            r.received_at,
            r.supplier,
            [pair("配送批次", r.delivery)],
            relation=r.purchase_receipt,
            right="receipts",
            flags=[not r.photo and "缺照片"],
        )
    for r in rows(
        c.LOT_MOVEMENT,
        "posting_date",
        "item_code lot_number from_warehouse to_warehouse quantity source_type source",
        right="receipts",
        submitted=False,
    ):
        kind = (
            "库存调拨"
            if r.from_warehouse and r.to_warehouse
            else "批次出库"
            if r.from_warehouse
            else "批次入库"
        )
        add(
            "inventory",
            kind,
            r,
            r.posting_date,
            r.item_code,
            [
                pair("批次", r.lot_number),
                pair("数量", r.quantity),
                pair("出库仓", r.from_warehouse),
                pair("入库仓", r.to_warehouse),
            ],
            relation=r.source,
            right="receipts",
            flags=[not r.quantity and "数量待核对"],
        )
    for r in rows(
        "Tongjianyun Meal Settlement",
        "applied_on",
        "state currency amount_text invoice_id",
        right="settle_detail",
        submitted=False,
    ):
        add(
            "finance",
            "结算申请",
            r,
            r.applied_on,
            f"{r.state} · {r.currency} {r.amount_text}",
            relation=r.invoice_id,
            right="settle_detail",
        )
    for right, kind, metric, module in (
        ("fund_detail", "资金收入", "income", regional_funds),
        ("expense_detail", "资金支出", "expense", regional_expenses),
    ):
        targets = {co: s for co, s in schools.items() if right in s["rights"]}
        if not targets:
            continue
        entries, status = module._collect(q, targets, now)
        for s in status:
            if s["issues_text"]:
                notes.add(f"{s['title']} · {kind} · {s['issues_text'][0]}")
        for v in entries:
            if v[metric] is None and not v["flags"]:
                continue
            if v["company"] not in targets:
                continue
            s = targets[v["company"]]
            matched = [
                key for key, title in s["sites"].items() if title == v["canteen"]
            ]
            r = frappe._dict(
                name=v["number"],
                company=v["company"],
                canteen=matched[0] if len(matched) == 1 else "",
            )
            amount = (
                f"{s['currency']} {v[metric]}"
                if v[metric] is not None
                else "金额待核对"
            )
            add(
                "finance",
                kind,
                r,
                v["date"],
                amount,
                [
                    pair("单据", v["document"]),
                    pair("归属", v["canteen"]),
                    pair("类别", v["category"]),
                ],
                right=right,
                source=v["key"],
                flags=list(v["flags"]),
            )
    return list(data.values()), sorted(notes)
