"""School filing and regional inspection of weekly inventory and monthly statements."""

import json
import secrets
from decimal import Decimal
from statistics import median

import frappe
from frappe.utils import getdate, now_datetime, today

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_board as board,
    nutrition_book as book,
    school_ledgers,
)

DT = "Tongjianyun Nutrition Report"
VIEWS = ("", "weekly", "monthly", "review", "history")
RIGHT = {"week": "nr_week", "month": "nr_month"}
READY = ("已审核", "已公示")
FIELDS = "name company kind period_start period_end unit_currency revision state filed_by preparer reviewer checked_by submitted_at reviewed_at published_at comment evidence modified totals alerts"
TOPIC = "regional_nutrition_reports"


def local():
    from tongjianyun.tongjianyun_supervision import menu_access

    u = frappe.session.user
    if u == "Guest" or not frappe.db.table_exists(DT):
        return {}
    manager = u == "Administrator" or roles.is_app_admin(u)
    if not manager:
        jobs = set(frappe.get_roles(u))
        if jobs.intersection(
            (*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES)
        ) or not jobs.intersection((roles.STOCK, roles.FINANCE, roles.DIRECTOR)):
            return {}
        if not frappe.db.exists(
            "User", dict(name=u, enabled=1, user_type="System User")
        ):
            return {}
        if any(c.allowed_values(k, u) for k in (c.CANTEEN, "Warehouse", "Cost Center")):
            return {}
        denied, _ = menu_access.restrictions()
        allowed = business_admin.allowed_companies(u) - denied.get(
            "Page:school-nutrition-reports", set()
        )
        if not allowed:
            return {}
        role = roles.DIRECTOR
    else:
        role, allowed = board._scope()
        jobs = set()
    rows, _ = directory._records(role, allowed)
    lead = manager or roles.DIRECTOR in jobs
    return {
        r["company"]: dict(
            r,
            local=True,
            lead=lead,
            rights={"nr_week", "nr_export", "stock_detail"}
            | ({"nr_month"} if lead or roles.FINANCE in jobs else set()),
        )
        for r in rows
        if r["company"] and not r["disabled"] and (manager or r["company"] in allowed)
    }


def scope(mode):
    c.require(mode in ("school", "regional"), "请选择有效入口。")
    if mode == "school":
        records = local()
    else:
        rows, _ = directory._records(*board._scope())
        records = {
            r["company"]: r
            for r in rows
            if r["company"]
            and not r["disabled"]
            and set(RIGHT.values()).intersection(r["rights"])
        }
    c.permission(records, "请核对学校及营养餐报表授权。")
    schools = {}
    for co in board._rows(
        "Company",
        dict(name=board._inside(records), is_group=0),
        "name default_currency creation",
    ):
        r = records[co.name]
        schools[co.name] = dict(
            id=co.name,
            title=r["school_name"],
            area=r["area_label"],
            currency=co.default_currency,
            registered=getdate(co.creation) if co.get("creation") else None,
            rights=set(r["rights"]),
            lead=r.get("lead", False),
            local=mode == "school",
            sites={},
        )
    if schools:
        for r in board._rows(
            c.CANTEEN,
            dict(company=board._inside(schools), disabled=0),
            "name company canteen_name",
        ):
            if r.company in schools:
                schools[r.company]["sites"][r.name] = r.canteen_name or r.name
    c.permission(schools)
    return schools


def context(filters):
    args = frappe.parse_json(filters) if isinstance(filters, str) else filters
    c.require(
        isinstance(args, dict)
        and all(isinstance(x, str) and len(x) <= 160 for x in args.values()),
        "请检查查询条件。",
    )
    now = getdate(today())
    view = args.get("view", "")
    c.require(view in VIEWS, "无效的报表视图。")
    schools = scope(args.get("mode", "regional"))
    kinds = [
        k for k, v in RIGHT.items() if any(v in s["rights"] for s in schools.values())
    ]
    kind = {"weekly": "week", "monthly": "month"}.get(
        view, args.get("kind") or kinds[0]
    )
    c.permission(kind in kinds)
    q = book.period(kind, args.get("day", ""), now)
    allowed = {k: s for k, s in schools.items() if RIGHT[kind] in s["rights"]}
    co = args.get("company", "")
    area = args.get("area", "")
    c.permission(not co or co in allowed)
    selected = {
        k: s
        for k, s in allowed.items()
        if (not co or co == k) and (not area or s["area"] == area)
    }
    c.permission(selected)
    q.update(
        dict(
            mode=args.get("mode", "regional"),
            view=view,
            now=now,
            kinds=kinds,
            allowed=allowed,
            selected=selected,
            area=area,
            company=co,
        )
    )
    return q


def _records(q, history=False):
    filters = dict(company=board._inside(q.selected), kind=q.kind)
    if not history:
        filters["period_start"] = q.start
    rows = board._rows(DT, filters, FIELDS)
    return sorted(
        (r for r in rows if r.company in q.selected and r.kind == q.kind),
        key=lambda r: (str(r.period_start), r.revision),
        reverse=True,
    )


def _row(s, q, r):
    # Historic filings take precedence even if migrated before the school's registration.
    prior = not r and s.get("registered") and q.end < s["registered"]
    state = r.state if r else ("建档前" if prior else "未报送")
    return dict(
        company=s["id"],
        title=s["title"],
        area=s["area"],
        state=state,
        revision=r.revision if r else 0,
        start=str(r.period_start if r else q.start),
        end=str(r.period_end if r else q.end),
        preparer=r.preparer if r else "",
        reviewer=r.reviewer if r else "",
        review_note=r.comment if r else ("本期结束时学校尚未建档，不计入应报。" if prior else ""),
        filed=str(r.submitted_at)[:16] if r else "",
        values=json.loads(r.totals) if r else {},
        currency=r.unit_currency if r else s["currency"],
        alerts=json.loads(r.alerts) if r else [],
        late=bool(state in ("未报送", "已退回", "已撤下") and q.now > q.due),
        exportable="nr_export" in s["rights"],
    )


def roster(q):
    by_co = {}
    for r in _records(q):
        by_co.setdefault(r.company, r)
    rows = [_row(s, q, by_co.get(k)) for k, s in q.selected.items()]
    if q.kind == "month":
        compare_costs(rows)
    return rows


def compare_costs(rows):
    """Compare a like-for-like, authorized cohort only. No effect on stored filings."""
    for metric, label in (("per_meal", "每餐耗用"), ("per_person", "生均支出")):
        groups = {}
        for row in rows:
            value = row["values"].get(metric)
            if row["state"] in READY and value is not None and Decimal(value) > 0:
                groups.setdefault(row["currency"], []).append((row, Decimal(value)))
        for group in groups.values():
            if len(group) < 3:
                continue
            mid = median(v for _, v in group)
            for r, v in group:
                if abs(v - mid) > mid * Decimal("0.30"):
                    r["alerts"].append(
                        f"{label}偏离所选学校中位数超 30%（中位数 {book.val(mid)}）"
                    )


def summary(rows, kind):
    rows = [r for r in rows if r["state"] != "建档前"]
    done = sum(r["state"] in (*READY, "待审核") for r in rows)
    aggregated = {}
    for r in rows:
        if r["state"] not in READY:
            continue
        group = aggregated.setdefault(r["currency"], dict(count=0, values={}))
        group["count"] += 1
        for name in (
            book.WEEK_FIELDS
            if kind == "week"
            else (
                "opening",
                "income",
                "expense",
                "grant",
                "fee",
                "balance",
                "closing",
                "used",
                "servings",
                "people",
            )
        ):
            v = r["values"].get(name)
            if v is not None:
                out = group["values"]
                out[name] = out.get(name, Decimal(0)) + Decimal(str(v))
    for group in aggregated.values():
        group["values"] = {
            k: book.val(v, 0 if k in ("people", "servings") else 2)
            for k, v in group["values"].items()
        }
    return dict(
        count=len(rows),
        filed=done,
        missing=len(rows) - done,
        late=sum(r["late"] for r in rows),
        alerts=sum(bool(r["alerts"]) or r["state"] == "已退回" for r in rows),
        rate=round(100 * done / len(rows), 1) if rows else None,
        approved=aggregated,
    )


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None):
    q = context(filters or {})
    rows = roster(q)
    history = q.view == "history"
    if history:
        rows = [_row(q.selected[r.company], q, r) for r in _records(q, True)]
        for r in rows:
            r["late"] = False
    data = dict(
        kind=q.kind,
        view=q.view,
        day=str(q.start),
        mode=q.mode,
        company=q.company,
        area=q.area,
    )
    return dict(
        filters=data,
        schools=[
            dict(id=k, title=s["title"], area=s["area"]) for k, s in q.allowed.items()
        ],
        kinds=q.kinds,
        start=str(q.start),
        end=str(q.end),
        today=str(q.now),
        due=str(q.due),
        closed=q.closed,
        labels=book.WEEK_FIELDS if q.kind == "week" else book.MONTH_FIELDS,
        rows=rows,
        stats={} if history else summary(rows, q.kind),
        ai=bool(
            not history
            and q.mode == "regional"
            and any(r["state"] in READY for r in rows)
            and flow._configured()
        ),
    )


def allowed(s, q, r):
    user = frappe.session.user
    if not s["local"]:
        return (
            ["退回"]
            if r
            and r.state == "已审核"
            and "nr_return" in s["rights"]
            and user not in (r.filed_by, r.checked_by)
            else []
        )
    if not r or r.state in ("已退回", "已撤下"):
        return ["提交审核"] if q.closed else []
    if not s["lead"]:
        return []
    if r.state == "待审核" and user != r.filed_by:
        return ["审核通过", "退回"]
    if r.state == "已审核":
        return (["确认公示"] if q.kind == "month" and user != r.filed_by else []) + [
            "撤下更正"
        ]
    if r.state == "已公示":
        return ["撤下更正"]
    return []


def _one(filters, company, revision=0, lock=False):
    q = context(filters)
    c.permission(isinstance(company, str) and company in q.selected)
    s = q.selected[company]
    q.selected = {company: s}
    if lock:
        frappe.db.get_value("Company", company, "name", for_update=True)
    c.require(str(revision).isdigit(), "无效的版本号。")
    # Lock the matching rows too: a concurrent submit must not reuse a stale status.
    rows = frappe.db.sql(
        "SELECT name,revision FROM `tabTongjianyun Nutrition Report` WHERE company=%s AND kind=%s AND period_start=%s ORDER BY revision DESC"
        + (" FOR UPDATE" if lock else ""),
        (company, q.kind, q.start),
        as_dict=True,
    )
    current = rows[0] if rows else None
    target = (
        next((r for r in rows if r.revision == int(revision)), None)
        if int(revision)
        else current
    )
    c.permission(not int(revision) or target)
    doc = frappe.get_doc(DT, target.name, for_update=lock) if target else None
    if doc:
        c.permission(
            doc.company == company
            and doc.kind == q.kind
            and getdate(doc.period_start) == q.start
        )
    return q, s, doc, bool(doc and doc.name != current.name)


def _version(r):
    return (
        school_ledgers.digest(r.name, str(r.modified), r.state, r.revision) if r else ""
    )


def _link(r):
    return (
        "/nutrition_statement?key=" + r.public_key
        if r and r.state == "已公示" and r.public_key
        else ""
    )


def _fingerprint(data):
    return school_ledgers.digest(json.dumps(data, sort_keys=True, ensure_ascii=False))


def _expose(data, s):
    if "stock_detail" not in s["rights"]:
        for item in data["items"]:
            item["history"] = []
    return data


@frappe.whitelist(methods=["GET"])
def detail(filters, company, revision=0):
    q, s, r, past = _one(filters, company, revision)
    archive = past or bool(int(revision)) or q.view == "history"
    draft = not r or not archive and r.state in ("已退回", "已撤下")
    data = book.build(s, q, q.now) if draft else json.loads(r.snapshot)
    actions = [] if archive else allowed(s, q, r)
    if data["issues"]:
        actions = []
    fingerprint = _fingerprint(data)
    return dict(
        data=_expose(data, s),
        version=_version(r),
        fingerprint=fingerprint,
        actions=actions,
        link=_link(r),
        revision=(r.revision if r else 0) + int(draft),
        state="草稿预览" if draft else r.state,
        evidence=r.evidence if r and not draft else "",
        comment=r.comment if r else "",
        preparer=r.preparer if r and not draft else "",
        reviewer=r.reviewer if r and not draft else "",
        filed=str(r.submitted_at or "") if r and not draft else "",
        reviewed=str(r.reviewed_at or "") if r and not draft else "",
        published=str(r.published_at or "") if r and not draft else "",
        exportable="nr_export" in s["rights"],
    )


@frappe.whitelist(methods=["POST"])
def act(filters, company, action, version, fingerprint, note="", confirm=""):
    q, s, r, _ = _one(filters, company, lock=True)
    c.require(
        q.view != "history" and version == _version(r), "报表已变化，请刷新后办理。"
    )
    c.permission(
        action in allowed(s, q, r), "当前状态或岗位不能办理，制表人不得审核自己的报表。"
    )
    now = now_datetime()
    user = frappe.session.user
    name = frappe.db.get_value("User", user, "full_name") or "经办人"
    if action in ("提交审核", "审核通过", "确认公示"):
        data = book.build(s, q, q.now)
        c.require(
            not data["issues"] and _fingerprint(data) == fingerprint,
            "依据不完整或已变化，请重新核对。",
        )
        if action != "提交审核":
            c.require(
                _fingerprint(json.loads(r.snapshot)) == fingerprint,
                "原始依据已变化，请退回或撤下后重新报送。",
            )
    if action == "提交审核":
        c.require(
            confirm == "exclusive", "请确认全校本期食堂仅核算营养餐，混合业务须先分账。"
        )
        proof = school_ledgers.clean(note, 120)
        num = r.revision + 1 if r else 1
        r = frappe.get_doc(
            dict(
                doctype=DT,
                record_key=school_ledgers.digest(company, q.kind, q.start, num),
                company=company,
                kind=q.kind,
                period_start=q.start,
                period_end=q.end,
                revision=num,
                state="待审核",
                unit_currency=s["currency"],
                submitted_at=now,
                filed_by=user,
                preparer=name,
                evidence=proof,
                totals=json.dumps(data["values"], ensure_ascii=False),
                alerts=json.dumps(data["flags"], ensure_ascii=False),
                snapshot=json.dumps(data, ensure_ascii=False),
            )
        )
        r.insert(ignore_permissions=True)
    else:
        if action == "审核通过":
            c.require(confirm == "review", "请确认核算范围、金额与供餐依据。")
            r.state = "已审核"
            r.reviewer = name
            r.checked_by = user
            r.reviewed_at = now
        elif action == "确认公示":
            c.require(confirm == "public", "请确认对外公示月结算汇总。")
            r.state = "已公示"
            r.public_key = secrets.token_hex(32)
            r.published_at = now
        else:
            r.comment = school_ledgers.clean(note, 180)
            r.state = "已退回" if action == "退回" else "已撤下"
            r.public_key = None
        r.save(ignore_permissions=True)
    directory._event(
        "营养餐报表" + action,
        r.name,
        f"{book.TITLES[q.kind]} · {q.start} · 第 {r.revision} 版",
        company,
    )
    return dict(state=r.state, link=_link(r))


def publication(key):
    import re

    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        return None
    r = frappe.db.get_value(
        DT,
        dict(public_key=key, kind="month", state="已公示"),
        ["snapshot", "published_at", "revision"],
        as_dict=True,
    )
    if not r or not r.published_at:
        return None
    data = json.loads(r.snapshot)
    return dict(
        school=data["school"],
        currency=data["currency"],
        start=data["start"],
        end=data["end"],
        published=str(r.published_at)[:10],
        revision=r.revision,
        note=book.NOTE,
        figures=[
            [label, data["values"][k]]
            for k, label in book.MONTH_FIELDS.items()
            if data["values"].get(k) is not None
        ],
        groups=data["groups"],
    )


def _xlsx(tables):
    import base64
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for title, lines in tables:
        sheet = wb.create_sheet(title)
        sheet.freeze_panes = "B2"
        c.require(len(lines) <= 50001, "报表超过五万行，请按校导出。")
        for i, line in enumerate(lines, 1):
            for j, v in enumerate(line, 1):
                cell = sheet.cell(i, j, v)
                if isinstance(v, str):
                    cell.data_type = "s"
                if i == 1:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor="147658")
                    sheet.column_dimensions[get_column_letter(j)].width = 23
        sheet.auto_filter.ref = sheet.dimensions
        sheet.page_setup.orientation = "landscape"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
    out = BytesIO()
    wb.save(out)
    c.require(out.tell() <= 16000000, "导出文件过大，请缩小范围。")
    return base64.b64encode(out.getvalue()).decode()


def _number(v):
    return Decimal(str(v)) if v is not None else None


@frappe.whitelist(methods=["POST"])
def download(filters, company="", revision=0, fingerprint=""):
    if not company:
        q = context(filters)
        c.permission(all("nr_export" in s["rights"] for s in q.selected.values()))
        labels = book.WEEK_FIELDS if q.kind == "week" else book.MONTH_FIELDS
        rows = dashboard(filters)["rows"]
        return _xlsx(
            [
                (
                    book.TITLES[q.kind],
                    [
                        [
                            "学校",
                            "开始",
                            "结束",
                            "状态",
                            "版次",
                            "币种",
                            *labels.values(),
                            "异常提示",
                        ]
                    ]
                    + [
                        [
                            r["title"],
                            r["start"],
                            r["end"],
                            r["state"],
                            r["revision"],
                            r["currency"],
                            *[_number(r["values"].get(k)) for k in labels],
                            "、".join(r["alerts"]),
                        ]
                        for r in rows
                    ],
                )
            ]
        )
    item = detail(filters, company, revision)
    c.permission(item["exportable"])
    c.require(item["fingerprint"] == fingerprint, "报表已变化，请刷新后导出。")
    d = item["data"]
    weekly = d["kind"] == "week"
    labels = book.WEEK_FIELDS if weekly else book.MONTH_FIELDS
    summary = [
        ["报表", book.TITLES[d["kind"]]],
        ["学校", d["school"]],
        ["食堂", "、".join(d["canteens"])],
        ["期间", d["start"] + " 至 " + d["end"]],
        ["统计截至", d["until"]],
        ["币种", d["currency"]],
        ["状态", item["state"]],
        ["版次", item["revision"]],
        ["制表", item["preparer"]],
        ["审核", item["reviewer"]],
        ["公示日期", item["published"]],
        ["核对提示", "、".join(d["issues"] + d["flags"])],
        [
            "核算范围",
            "学校食堂账 · 未报送草稿待核定"
            if item["state"] == "草稿预览"
            else "学校确认的营养餐专账",
        ],
    ]
    summary.extend([name, _number(d["values"].get(k))] for k, name in labels.items())
    tables = [("报表汇总", summary)]
    if weekly:
        header = ["食堂", "仓库", "食材编码", "食材名称", "规格", "单位"]
        tables.append(
            (
                "食材进销存",
                [
                    [
                        *header,
                        *[
                            name + t
                            for name in labels.values()
                            for t in ("数量", "金额")
                        ],
                        "提示",
                    ]
                ]
                + [
                    [
                        r["site"],
                        r["store"],
                        r["code"],
                        r["food"],
                        r.get("spec"),
                        r["unit"],
                        *[_number(x) for k in labels for x in r["values"][k]],
                        "、".join(r["flags"]),
                    ]
                    for r in d["items"]
                ],
            )
        )
        history = [
            [r["store"], r["food"], *h[:3], *map(_number, h[3:])]
            for r in d["items"]
            for h in r["history"]
        ]
        if history:
            tables.append(
                (
                    "原始流水",
                    [
                        [
                            "仓库",
                            "食材",
                            "日期",
                            "来源单据",
                            "业务",
                            "变动量",
                            "变动额",
                            "结存量",
                            "结存额",
                        ],
                        *history,
                    ],
                )
            )
    else:
        summary.append(["口径", book.NOTE])
        tables.append(
            (
                "分类收支",
                [["收支", "类别", "金额"]]
                + [[a, b, _number(v)] for a, b, v in d["groups"]],
            )
        )
    return _xlsx(tables)


def ai_report(filters):
    q = context(filters)
    c.permission(q.mode == "regional" and q.view != "history" and flow._configured())
    rows = roster(q)
    st = summary(rows, q.kind)
    c.require(len(st["approved"]) == 1, "请仅选择有已审核报表的同币种学校。")
    sites = [s for s in q.selected.values() if s["sites"]]
    c.require(sites, "暂无有效食堂。")
    s = sites[0]
    group = next(iter(st["approved"].values()))
    labels = book.WEEK_FIELDS if q.kind == "week" else book.MONTH_FIELDS
    facts = {
        "应报学校数": st["count"],
        "逾期未报数": st["late"],
        "异常报表数": st["alerts"],
        "已审核学校数": group["count"],
        **{labels[k]: v for k, v in group["values"].items()},
    }
    if q.kind == "month":
        per = [
            Decimal(r["values"]["per_meal"])
            for r in rows
            if r["state"] in READY and r["values"].get("per_meal") is not None
        ]
        if per:
            facts.update({"最低每餐耗用": str(min(per)), "最高每餐耗用": str(max(per))})
    data = dict(
        mode=q.mode,
        view=q.view,
        day=str(q.start),
        area=q.area,
        company=q.company,
        kind=q.kind,
    )
    return frappe._dict(company=s["id"], name=sorted(s["sites"])[0]), dict(
        topic=TOPIC,
        date=data,
        period=f"{q.start} 至 {q.end}",
        title="营养餐报表分析",
        facts=facts,
        basis=school_ledgers.digest(
            sorted((r["company"], r["revision"], r["state"]) for r in rows)
        ),
    )


@frappe.whitelist(methods=["GET"])
def preview(filters):
    site, report = ai_report(filters)
    return dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))


@frappe.whitelist(methods=["POST"])
def analyze(filters, fingerprint, consent):
    c.require(consent == "DeepSeek", "请先核对分析内容。")
    site, report = ai_report(filters)
    c.require(fingerprint == flow._fingerprint(site, report), "请重新预览。")
    prompt = (
        "根据当期同币种匿名汇总生成营养餐监管分析报告，金额仅含审核通过的报表。核对食材耗用、人均费用、库存与支出、补助和报送异常，列核实建议。缺失值不可推算，领用不重复计入支出，不做违规结论。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
