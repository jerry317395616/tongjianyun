"""Thin mobile endpoint shared by phone, PC and the WeChat web-view."""

from datetime import timedelta
import json
import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.tongjianyun_school import registers
from tongjianyun.tongjianyun_supervision import (
    directory,
    food_scope,
    food_proposals as proposals,
    school_ledgers as ledgers,
)
from tongjianyun.tongjianyun_cockpit.access import text
from . import access as a, journal as j, stock, field


@frappe.whitelist(methods=["GET"])
def options():
    schools = a.schools()
    c.permission(bool(schools), "请使用已获授权的学校或监管账号")
    roles, admin = a.school.identity()
    region = a._region()
    return dict(
        regional=bool(region),
        user=a.scoped_user(),
        label=frappe.db.get_value("User", frappe.session.user, "full_name"),
        roles=[a.r.ADMIN]
        if admin
        else [region]
        if region
        else sorted(roles.intersection(a.r.SCHOOL_ROLES)),
        today=str(getdate()),
        schools={
            co: {k: v.canteen_name or k for k, v in sites.items()}
            for co, sites in sorted(
                schools.items(), key=lambda pair: a.SCHOOL_ONLY in pair[1]
            )
        },
    )


def pending(ctx):
    cards = []

    def add(k, n, s, **detail):
        if n and k in ctx.actions:
            cards.append(dict(kind=k, count=n, title=s, **detail))

    if "accept" in ctx.actions:
        deliveries = stock.deliveries(ctx)
        add("accept", len(deliveries), "核对配送与验收")
    if "fix" in ctx.actions:
        f = dict(ctx.filters, progress="待整改", assigned_to=ctx.actor)
        add(
            "fix",
            len(
                frappe.get_list(c.FINDING, filters=f, pluck="name", limit_page_length=0)
            ),
            "待我整改",
        )
    if "dispatch" in ctx.actions or "issue" in ctx.actions:
        if "dispatch" in ctx.actions:
            queue = entries(ctx, "dispatch")
            held = sum(not row["actions"] for row in queue)
            add("dispatch", len(queue) - held, "已审核待领用")
            add("dispatch", held, "历史补录待核对")
        if (
            ctx.manager
            and "issue" in ctx.actions
            and "reviews" not in (ctx.features or {})
        ):
            tasks = frappe.get_all(
                a.school.ENTRY,
                filters=dict(ctx.filters, kind="issue", state="待审核", day=ctx.day),
                fields=["person", "state", "day"],
            )
            add(
                "issue",
                sum(
                    t.person != ctx.actor
                    and t.state == "待审核"
                    and getdate(t.day) == ctx.day
                    for t in tasks
                ),
                "出库申请待审核",
            )
    if (
        "request" in ctx.actions
        and "reviews" not in (ctx.features or {})
        and frappe.has_permission(a.MR, "submit")
    ):
        add(
            "request",
            sum(bool(r.get("actions")) for r in journal_rows(ctx, "request")),
            "采购申请待复核",
        )
    if "sample" in ctx.actions and frappe.has_permission(c.SAMPLE, "write"):
        add(
            "sample",
            len(
                frappe.get_list(
                    c.SAMPLE,
                    filters=dict(
                        ctx.filters,
                        docstatus=1,
                        dispose_after=["<=", ctx.now],
                        disposed_at=["is", "not set"],
                    ),
                    pluck="name",
                    limit_page_length=0,
                )
            ),
            "到期留样待处置",
        )
    if ctx.day == ctx.today:
        off_service = None
        for k, label in a.CONTROLS.items():
            if (
                not frappe.has_permission(ops.SAFETY, "submit")
                or k not in ctx.actions
                or k == "weekly"
                and ctx.day.weekday() < 4
                or k == "monthly"
                and (ctx.day + timedelta(days=1)).month == ctx.day.month
            ):
                continue
            if not frappe.db.exists(
                ops.SAFETY,
                dict(ctx.filters, service_date=ctx.day, period=label, docstatus=1),
            ):
                if off_service is None:
                    from tongjianyun.canteen_ops import term_schedule

                    off_service = term_schedule.off_service_day(ctx.site, ctx.day)
                # A non-service date does not cancel a safety duty.
                add(
                    k,
                    1,
                    label + ("待核对" if off_service else "待填报"),
                    day=str(ctx.day),
                    off_service=off_service,
                    duty=a.r.DIRECTOR if k == "monthly" else a.r.SAFETY,
                )
    return cards


@frappe.whitelist(methods=["GET"])
def home(company, canteen, day=""):
    ctx = a.context(company, canteen, day=day)
    recent = (
        frappe.get_all(
            a.DT,
            filters=dict(
                ctx.filters,
                actor=ctx.actor,
                kind=["in", [*ctx.actions, *ctx.features]],
                work_date=ctx.day,
            ),
            fields=["kind", "reference", "creation"],
            order_by="creation desc",
            limit_page_length=0,
        )
        if ctx.actions or ctx.features
        else []
    )
    from . import preferences

    from tongjianyun.tongjianyun_visual.terminal import shortcuts

    tasks = pending(ctx) if not ctx.regional else []
    return dict(
        actions=ctx.actions,
        user=a.scoped_user(),
        features=ctx.features,
        personal=preferences.present(ctx, tasks),
        terminal=shortcuts(ctx),
        regional=bool(ctx.regional),
        school_only=ctx.school_only,
        date=str(ctx.day),
        now=str(ctx.now)[:19],
        tasks=tasks,
        done=len(recent),
        manager=ctx.manager,
        recent=[
            dict(
                title=ctx.actions.get(v.kind) or ctx.features[v.kind],
                kind=v.kind,
                id=v.reference,
                time=str(v.creation)[11:16],
            )
            for v in recent[:10]
        ],
    )


def journal_rows(ctx, k):
    filters = dict(ctx.filters, kind=k, work_date=ctx.day)
    data = []
    dt = {"request": a.MR, "in": a.ST, "out": a.ST, "return": a.PR}.get(k)
    if dt and not frappe.has_permission(dt, "submit") and not ctx.manager:
        filters["actor"] = ctx.actor
    seen = set()
    for row in frappe.get_all(
        a.DT,
        filters=filters,
        fields="name actor reference payload creation record_type".split(),
        order_by="creation asc",
    ):
        key = row.reference
        if key in seen:
            continue
        seen.add(key)
        payload = json.loads(row.payload)
        result = payload["result"]
        out = dict(
            id=key,
            job=row.name,
            title=ctx.actions[k],
            fields={"经办人": row.actor, "上传时间": str(row.creation)[:19]},
            state=result["state"],
            actions=[],
        )
        if payload["scales"]:
            out["fields"]["称重依据"] = "、".join(
                f"{x['ref']} {x['kg']}kg " + x["reason"] for x in payload["scales"]
            )
        if k == "count":
            if row.record_type != "实盘" or result.get("store") not in ctx.stores:
                continue
            out.update(lines=result["lines"])
            out["fields"].update({"库房": result["store"], "说明": result["reason"]})
            if frappe.db.exists(a.DT, dict(kind="adjusted", reference=row.name)):
                out["state"] = "已生成调整单"
            elif all(
                c.decimal(line["qty"]) == c.decimal(line["book"])
                for line in result["lines"]
            ):
                out["fields"]["盘点结果"] = "账实相符，无需调整"
                from . import quarantine
                quarantine.offer(ctx, row, result, out)
            elif (
                ctx.day == ctx.today
                and row.actor != ctx.actor
                and "DocType:" + a.SC not in ctx.denied
                and frappe.has_permission(a.SC, "create")
            ):
                out["actions"] = ["生成调整草稿"]
        else:
            if row.record_type != dt or not frappe.db.exists(
                dt, dict(company=ctx.co, name=key)
            ):
                continue
            doc = frappe.get_doc(dt, key)
            if not stock.document_stores(doc) <= set(ctx.stores) or (
                row.actor != ctx.actor and not doc.has_permission("read")
            ):
                continue
            out.update(
                version=str(doc.modified),
                state=["待复核", "已提交", "已取消"][int(doc.docstatus)],
                lines=[
                    dict(
                        code=r.item_code,
                        title=r.item_name,
                        unit=r.uom,
                        qty=r.qty,
                        store=r.get("warehouse")
                        or r.get("s_warehouse")
                        or r.get("t_warehouse"),
                    )
                    for r in doc.items
                ],
            )
            out["fields"]["说明"] = doc.title if k == "request" else doc.remarks
            if k == "out" and result.get("issues"):
                out["fields"]["原出库申请"] = "、".join(result["issues"])
            if k == "request":
                out["fields"]["需用日期"] = str(doc.schedule_date)
            if (
                not doc.docstatus
                and "DocType:" + dt not in ctx.denied
                and doc.has_permission("submit")
                and ctx.actor != row.actor
            ):
                out["actions"] = ["复核提交"]
            if k == "in" and doc.docstatus == 1 and doc.purpose == "Material Receipt":
                if frappe.db.exists(c.LOT_MOVEMENT, dict(source_type=dt, source=key)):
                    out["fields"]["批次"] = "已核验"
                else:
                    out["fields"]["批次"] = "待补全，暂不可领用"
                    if (
                        ctx.actor != row.actor
                        and "DocType:" + dt not in ctx.denied
                        and doc.has_permission("submit")
                    ):
                        out["actions"] = ["补全批次"]
        if k in a.MOVES:
            out["photo"] = bool(payload.get("proof"))
        data.append(out)
    if k == "request" and frappe.has_permission(a.MR, "read"):
        # Include purchases created on the PC. Do not confirm unrelated drafts here.
        for key in frappe.get_list(
            a.MR,
            filters=dict(
                company=ctx.co,
                transaction_date=ctx.day,
                material_request_type="Purchase",
            ),
            pluck="name",
            limit_page_length=0,
        ):
            if key in seen:
                continue
            doc = frappe.get_doc(a.MR, key)
            if (
                not doc.items
                or not stock.document_stores(doc) <= set(ctx.stores)
                or not doc.has_permission("read")
            ):
                continue
            data.append(
                dict(
                    id=key,
                    title=doc.title or "采购申请",
                    state=stock.display_status(doc.status),
                    fields={"需用日期": doc.schedule_date, "经办人": doc.owner},
                    lines=[
                        dict(
                            code=r.item_code,
                            title=r.item_name,
                            unit=r.uom,
                            qty=r.qty,
                            store=r.warehouse,
                        )
                        for r in doc.items
                    ],
                )
            )
    return data[::-1]


def entries(ctx, k):
    if k == "dispatch":
        q = frappe._dict(start=ctx.day - timedelta(days=365), end=ctx.today)
        return [
            dict(
                id=v["key"],
                title="领用 · " + v["day"],
                day=v["day"],
                version=v["version"],
                state=v["stock_status"] or v["state"],
                review_issue=bool(
                    v.get("candidate") and "issue" in (ctx.actions or {})
                ),
                fields=(
                    dict(
                        v["values"],
                        提示="已有疑似补录，已暂停出库。请核对原申请和补录凭证。"
                        if v.get("candidate")
                        else "已暂停出库，请库管核对原申请和历史补录。",
                    )
                    if v["stock_status"]
                    else v["values"]
                ),
                actions=[] if v["stock_status"] else ["确认出库"],
            )
            for v in registers.records(ctx, "issue", q)
            if v["state"] == "已审核"
            and not v["stock"]
            and v["values"]["库房"] in ctx.stores
        ]
    q = frappe._dict(start=ctx.day, end=ctx.day)
    rows = []
    for v in registers.records(ctx, k, q):
        actions = []
        if k in registers.APPROVAL:
            if v["state"] == "待审核" and ctx.manager and not v["self_review"]:
                actions = ["审核通过", "退回"]
            if (
                v["state"] == "已审核"
                and k == "loss"
                and registers.stock_allowed(ctx)
                and not v["stock"]
            ):
                actions = ["生成损耗出库"]
        if k in ("issue", "loss") and v["values"]["库房"] not in (
            ctx.loss_stores if k == "loss" else ctx.stores
        ):
            continue
        rows.append(
            dict(
                id=v["key"],
                title=ctx.actions[k],
                fields=v["values"],
                state=v["stock_status"] or v["state"],
                version=v["version"],
                photo=v["image"],
                actions=actions,
            )
        )
    if k == "checks":
        from tongjianyun.tongjianyun_supervision import workforce

        existing = {(x["fields"]["人员"], x["fields"]["检查类型"]) for x in rows}
        for item in frappe.get_all(
            workforce.CHECK,
            filters=dict(ctx.filters, check_date=ctx.day),
            fields=["name", "employee", "period", "outcome", "handling", "modified"],
        ):
            if (item.employee, item.period) not in existing:
                rows.append(
                    dict(
                        id=item.name,
                        title=item.period,
                        state=item.outcome,
                        fields={
                            "人员": item.employee,
                            "处理": item.handling,
                            "更新时间": str(item.modified)[:16],
                        },
                    )
                )
    return rows


def records(ctx, k):
    dt, day_field = {
        "sample": (c.SAMPLE, "meal_date"),
        "visit": (c.COMPANION, "meal_date"),
        "fix": (c.FINDING, None),
        "training": (c.TRAINING, "training_date"),
    }.get(k, (ops.SAFETY, "service_date"))
    if not frappe.has_permission(dt, "read"):
        return []
    filters = ctx.filters.copy()
    if day_field:
        filters.update({day_field: ctx.day, "docstatus": 1})
    else:
        filters["progress"] = ["in", ["待整改", "待复核"]]
    if k in a.CONTROLS:
        filters["period"] = a.CONTROLS[k]
    keys = frappe.get_list(dt, filters=filters, pluck="name", limit_page_length=0)
    if k == "sample":
        keys += frappe.get_list(
            dt,
            filters=dict(
                ctx.filters,
                docstatus=1,
                dispose_after=["<=", ctx.now],
                disposed_at=["is", "not set"],
            ),
            pluck="name",
            limit_page_length=0,
        )
    result = []
    for key in dict.fromkeys(keys):
        doc = frappe.get_doc(dt, key)
        out = dict(
            id=key,
            title=ctx.actions[k],
            state="已提交",
            version=str(doc.modified),
            actions=[],
            photo=bool(doc.get("photo") or doc.get("evidence")),
        )
        if k == "sample":
            due = (
                not doc.disposed_at
                and doc.dispose_after
                and doc.dispose_after <= ctx.now
            )
            out.update(
                title=doc.external_dish
                or frappe.db.get_value("BOM", doc.dish, "item_name")
                or doc.dish,
                state="已处置" if doc.disposed_at else "待处置" if due else "留样中",
                fields={
                    "餐次": doc.meal_type,
                    "重量": str(doc.weight) + " g",
                    "位置": doc.storage_location,
                    "留样": doc.sampled_at,
                    "到期": doc.dispose_after,
                    "留样人": doc.operator,
                },
            )
            if due and doc.has_permission("write"):
                out["actions"] = ["到期处置"]
        elif k == "visit":
            out.update(
                title=doc.meal_type + " · " + doc.evaluation,
                fields={
                    "时间": doc.attended_at,
                    "意见": doc.feedback,
                    "陪餐人": frappe.db.get_value("User", doc.companion, "full_name"),
                },
            )
        elif k == "training":
            out.update(
                title=doc.topic,
                fields={
                    "讲师": doc.trainer,
                    "参加人员": doc.employee,
                    "时长": doc.hours,
                    "结果": doc.result,
                },
            )
        elif k == "fix":
            out.update(
                title=doc.finding_title,
                state=doc.progress,
                fields={
                    "问题": doc.description,
                    "期限": doc.due_date,
                    "负责人": doc.assigned_to,
                    "整改": doc.rectification,
                },
            )
            if doc.has_permission("write"):
                if doc.progress == "待整改" and doc.assigned_to == ctx.actor:
                    out["actions"] = ["提交整改"]
                if (
                    doc.progress == "待复核"
                    and doc.assigned_to != ctx.actor
                    and ctx.manager
                ):
                    out["actions"] = ["通过", "退回"]
        else:
            out.update(
                fields={
                    "总结": doc.summary,
                    "签名": doc.signed_by,
                    **{
                        x.control: x.result + " " + (x.observation or "")
                        for x in doc.checks
                    },
                }
            )
        result.append(out)
    return result


@frappe.whitelist(methods=["GET"])
def issue_match(company, canteen, day, key, version):
    """Show the matched credential only when an authorized operator opens that issue."""
    ctx = a.context(company, canteen, "dispatch", day)
    c.permission("issue" in ctx.actions and registers.stock_allowed(ctx))
    key = text(key, 140, True)
    version = text(version, 60, True)
    rows = registers.records(ctx, "issue", frappe._dict(start=ctx.day, end=ctx.day))
    row = next(
        (
            r
            for r in rows
            if r["key"] == key and r["day"] == str(ctx.day) and r["version"] == version
        ),
        None,
    )
    c.require(
        row
        and row["state"] == "已审核"
        and not row["stock"]
        and row.get("candidate")
        and row["values"]["库房"] in ctx.stores,
        "申请或补录凭证已变化，请刷新后核对。",
    )
    doc = c.linked(a.ST, row["candidate"])
    c.permission(doc.company == ctx.co)
    c.require(
        doc.docstatus == 1 and len(doc.items) == 1,
        "仅可关联已提交的单行补录出库凭证，请先在原单核对。",
    )
    return dict(entry=doc.name, date=str(doc.posting_date))


@frappe.whitelist(methods=["GET"])
def panel(company, canteen, kind, day="", key=""):
    ctx = a.context(company, canteen, kind, day)
    return view(ctx, kind, key)


def view(ctx, k, key=""):
    result = dict(
        stores=list(ctx.stores), rows=[], date=str(ctx.day), now=str(ctx.now)[:19]
    )
    if k in ("request", "issue", "inventory", "in", "out", "count", "loss"):
        result["foods"] = stock.catalog(ctx)
        if "inventory" in ctx.actions:
            result["balances"] = stock.balances(ctx)
    if k == "count":
        account = stock.opening_balance(ctx.co)
        if account is not None:
            result["notice"] = (
                "本校首次盘点。复核后生成期初库存草稿，请财务核对估值和期初科目。"
                if account
                else "本校尚无库存流水。可先登记实盘，请财务确认期初临时开账科目后再调整。"
            )
    if k in ("request", *a.MOVES):
        result["rows"] = journal_rows(ctx, k)
        if k == "out":
            result["issues"] = [
                row
                for row in entries(ctx, "dispatch")
                if row["actions"]
                and row["fields"]["食材"] in result["foods"]
                and row["day"] <= str(ctx.day)
            ]
        if k == "in" and any(row.get("actions") for row in result["rows"]):
            from .supplement import vendors

            result["vendors"] = vendors(ctx)
        if k == "return" and key:
            doc = stock.original(ctx, key)
            result["receipt"] = stock.return_options(ctx, doc)
    elif k == "accept":
        result["rows"] = stock.deliveries(ctx)
        if key:
            result["receipt"] = stock.inspection(ctx, key)
    elif k == "orders":
        c.require(key in ("", "history30"), "请选择下单日或近30天")
        start = ctx.day - timedelta(days=29) if key == "history30" else None
        result["rows"] = stock.orders(ctx, start=start)
        result["order_start"] = str(start) if start else ""
    elif k == "history":
        result["rows"] = stock.history(ctx)
    elif k in (*a.REG, "dispatch"):
        result["rows"] = entries(ctx, k)
        if (
            k in ("issue", "dispatch", "loss")
            and a.CAT not in ctx.denied
            and frappe.has_permission("Item", "read")
        ):
            codes = {r["fields"].get("食材") for r in result["rows"]} - {None, ""}
            if codes:
                foods = result.get("foods") or stock.catalog(ctx, sorted(codes))
                for row in result["rows"]:
                    row["food_name"] = foods.get(row["fields"].get("食材"), {}).get(
                        "name"
                    )
        if k == "loss":
            choices = {}
            choices.update(
                food={code: item["name"] for code, item in result["foods"].items()},
                store=ctx.loss_stores,
            )
            result.update(spec=registers.spec(k), options=choices)
        elif k not in ("issue", "dispatch"):
            result.update(spec=registers.spec(k), options=registers.options(ctx, k))
    elif k in ledgers.FORMS:
        previous = ledgers.dashboard(ctx.id, str(ctx.day))["rows"].get(k, {})
        result.update(labels=ledgers.FORMS[k], previous=previous)
    elif k in ("visit", "sample"):
        dt = c.COMPANION if k == "visit" else c.SAMPLE
        result.update(
            rows=records(ctx, k),
            sources=field.sources(ctx),
            create=frappe.has_permission(dt, "create")
            and frappe.has_permission(dt, "submit"),
        )
        if k == "visit":
            result["visitors"] = field.visits(ctx)
    elif k in a.CONTROLS:
        from tongjianyun.canteen_ops import service_flow as flow

        if frappe.db.exists(
            "Workflow",
            {"name": "本周供餐", "document_type": flow.SERVICE, "is_active": 1},
        ):
            monday = flow.monday_of(ctx.day)
            service = flow._week_for_stage(ctx.co, ctx.id, monday)
            if not service or service.workflow_state not in flow._source_submit_states(
                ops.SAFETY
            ):
                status = (
                    f"处于「{service.workflow_state}」"
                    if service and service.workflow_state
                    else "尚未创建"
                )
                result["notice"] = (
                    f"{monday} 的供餐周总单{status}。请联系园务负责人在「供餐全流程」"
                    "核对本周阶段。可先记录现场情况，待阶段开放后刷新再提交。"
                )
                result["defer"] = True
        result.update(
            rows=records(ctx, k),
            create=frappe.has_permission(ops.SAFETY, "submit")
            and frappe.has_permission(ops.SAFETY, "create"),
            controls=ops.CHECKS[a.CONTROLS[k]],
            workers=field.assignees(ctx),
            prior=ops.review_period(ctx.id, a.CONTROLS[k], str(ctx.day))
            if k != "daily"
            else [],
        )
    elif k == "training":
        result.update(
            rows=records(ctx, k),
            create=frappe.has_permission(c.TRAINING, "submit")
            and frappe.has_permission(c.TRAINING, "create"),
            workers=registers.options(ctx, "checks")["worker"],
        )
    elif k == "fix":
        result["rows"] = records(ctx, k)
    elif k == "food":
        schools, admin = food_scope.scope()
        food_scope.eligible(schools, ctx.co)
        result.update(
            rows=[
                row
                for row in proposals.listing(
                    ctx.co, schools[ctx.co]["rights"], admin, False
                )
                if row["actions"]
            ],
            nutrients=proposals.NUTRIENTS,
        )
    if (
        k in ("in", "out", "return", "count", "accept", "dispatch", "devices")
        and "devices" in ctx.actions
    ):
        result.update(j.recent(ctx))
    return result


@frappe.whitelist(methods=["POST"])
def image(company, canteen, kind, key, day=""):
    ctx = a.context(company, canteen, kind, day)
    if kind in a.REG:
        return registers.photo(company, canteen, kind, key)
    if kind in ledgers.FORMS:
        return ledgers.image(canteen, str(ctx.day), kind)
    if kind in a.MOVES:
        row = next(
            (r for r in journal_rows(ctx, kind) if r["id"] == key and r.get("photo")),
            None,
        )
        c.permission(row)
        entry = a.checked(ctx, a.DT, row["job"])
        target = (
            entry
            if kind == "count"
            else frappe.get_doc(entry.record_type, entry.reference)
        )
        directory._event("移动查看凭证", entry.name, kind, company)
        return j.photo(target, json.loads(entry.payload)["proof"])
    mapping = {
        "sample": c.SAMPLE,
        "visit": c.COMPANION,
        "training": c.TRAINING,
        "fix": c.FINDING,
        "accept": c.RECEIVING,
    }
    c.permission(kind in mapping)
    doc = a.checked(ctx, mapping[kind], key)
    doc.check_permission("read")
    directory._event("移动查看凭证", doc.name, kind, company)
    return j.photo(doc, doc.get("photo") or doc.get("evidence"))


def save(ctx, k, d):
    c.require(ctx.day <= ctx.today, "不可提前登记作业")
    if k == "count" and d.get("op") == "隔离过期批次":
        from . import quarantine
        return quarantine.transfer(ctx, d)
    if k == "in" and d.get("op") == "补全批次":
        return stock.approve(ctx, k, d)
    if k in ("request", *a.MOVES) and d.get("op") in ("复核提交", "生成调整草稿"):
        return stock.approve(ctx, k, d)
    if k == "loss" and d.get("op") == "生成损耗出库":
        name = registers.stock_draft(ctx.co, ctx.id, k, d["key"], d["version"])
        return dict(type=a.ST, id=name, state="已生成出库草稿")
    if k in ("request", "issue") and not d.get("op"):
        return stock.request(ctx, k, d)
    if k in a.REG:
        c.require(
            d.get("op") in ("审核通过", "退回", "提交")
            or (not d.get("op") and k != "issue"),
            "请核对操作",
        )
        return field.register(ctx, k, d)
    if k in ledgers.FORMS:
        return field.ledger(ctx, k, d)
    if k in a.CONTROLS:
        return field.control(ctx, k, d)
    fn = {
        "in": stock.movement,
        "out": stock.movement,
        "count": stock.movement,
        "return": stock.returns,
        "accept": stock.accept,
        "dispatch": stock.dispatch,
        "visit": field.capture,
        "sample": field.capture,
        "fix": field.fix,
        "training": field.training,
        "food": field.review,
    }.get(k)
    c.permission(fn)
    return fn(ctx, k, d)


@frappe.whitelist(methods=["POST"])
def submit(data):
    d = directory._object(data)
    c.permission(d.get("user") == a.scoped_user(), "登录账号已变化，请重新打开工作台")
    k = text(d.get("kind"), 60, True)
    directory._locked()
    ctx = a.context(d.get("company"), d.get("canteen"), k, d.get("day"))
    c.require(str(ctx.day) == d.get("day"), "请确认业务日期")
    result = j.run(ctx, k, d, save)
    frappe.publish_realtime(
        "tjy_mobile_changed", {"day": str(ctx.day)}, user=ctx.actor, after_commit=True
    )
    return result
