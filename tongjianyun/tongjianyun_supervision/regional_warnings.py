"""Regional and delegated local warning views. Only the scheduled job sends messages."""

import json
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime, today
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    alarm_findings as cases,
    alarm_input,
    balance_basis,
    directory,
    regional_board as board,
    school_ledgers,
    warning_engine as engine,
    warning_rules as rules,
)

VIEWS = ("", "records", "cycles", "receivers", "messages", "cases", "analysis")
ACCESS = {
    "cycles": "warn_cycles",
    "receivers": "warn_people",
    "messages": "warn_people",
}
STATES = (
    "待核对",
    "待整改",
    "待复核",
    "已销项",
    "已恢复",
    "待跟进",
    "高风险未结",
    "逾期未结",
    "已销项或恢复",
)
CLOSED = ("已销项", "已恢复")
TOPIC = "regional_warnings"


def _query(filters):
    raw = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    c.require(isinstance(raw, dict), "请核对查询条件。")
    q = frappe._dict()
    for k in (
        "mode",
        "view",
        "company",
        "area",
        "site",
        "kind",
        "status",
        "level",
        "search",
        "start",
        "end",
    ):
        v = raw.get(k, "")
        c.require(isinstance(v, str) and len(v) <= 180, "筛选条件无效。")
        q[k] = v.strip()
    local = q.mode == "school"
    c.require(
        q.mode in ("", "school")
        and q.view in VIEWS
        and q.status in ("", *STATES)
        and q.level in ("", "高", "一般")
        and (not q.kind or q.kind in rules.KINDS),
        "请核对筛选条件。",
    )
    c.permission(not local or q.view in ("cycles", "receivers"))
    now = getdate(today())
    q.start, q.end = board._period(
        q.start or str(now - timedelta(days=29)), q.end or str(now), now
    )
    c.require(q.end <= now, "查询日期不得超过今天。")
    schools = rules.schools(local)
    allowed = {
        k: s
        for k, s in schools.items()
        if q.view not in ACCESS or ACCESS[q.view] in s["rights"]
    }
    selected = {
        k: s
        for k, s in allowed.items()
        if (not q.company or q.company == k) and (not q.area or q.area == s["area"])
    }
    c.permission(not (q.company or q.area) or selected)
    if q.kind:
        c.permission(any(q.kind in s["kinds"] for s in selected.values()))
    rules.attach(selected)
    c.permission(not q.site or (q.company and q.site in selected[q.company]["sites"]))
    return q, allowed, selected, now


def _rule_rows(s, docs, policies, view):
    co = s["id"]
    people = rules.staff(co) if view == "receivers" else {}
    basis = balance_basis.rules([co])[co] if "fund" in s["kinds"] else {}
    for k in rules.KINDS:
        if k not in s["kinds"]:
            continue
        doc = docs.get((co, k))
        mode = doc.mode if doc else "继承"
        custom = mode == "自定义"
        legacy = mode == "继承" and k in rules.LEGACY
        cfg = rules.config(doc)
        for site in s["sites"] if k in rules.LEGACY else [""]:
            policy = policies.get(site)
            channel = "站内信" if custom or legacy and policy else "仅展示"
            if mode == "关闭":
                channel = "通知关闭"
            cycle = "按发现日"
            if k in rules.EXPIRY:
                cycle = f"提前 {rules.threshold(k, policy, doc)} 天"
            if k == "fund":
                cycle = f"连续赤字 {basis['months']} 个月"
            receiver = "—"
            if view == "receivers":
                if custom:
                    names = [
                        people[v]["label"] if v in people else "接收人已失效"
                        for v in cfg["users"]
                    ]
                    receiver = "、".join(
                        (["食堂负责人"] if cfg["manager"] else [])
                        + cfg["roles"]
                        + names
                    )
                    count = len(engine.recipients(s, site, cfg, people))
                    receiver += f" · 当前匹配 {count} 人"
                elif legacy and policy:
                    manager = s["info"][site].manager
                    name = (
                        frappe.db.get_value(
                            "User", dict(name=manager, enabled=1), "full_name"
                        )
                        if manager
                        else ""
                    )
                    receiver = f"食堂负责人 · {name or '未配置或停用'}"
            yield dict(
                kind=k,
                site=site,
                mode=mode,
                channel=channel,
                cycle=cycle,
                receiver=receiver,
                second=cfg["second"],
                repeat=cfg["repeat"],
                escalate=cfg["escalate"],
                delegated=bool(doc and doc.delegated),
                editable="warn_edit" in s["rights"],
                policy=bool(policy),
                effective=str(doc.effective_on) if doc else "",
            )


def _row(s, r, f, now):
    state = engine.status(r, f)
    late = state not in CLOSED and (
        (f and f.due_date and getdate(f.due_date) < now)
        or (r.kind in rules.EXPIRY and getdate(r.due_on) < now)
        or r.kind in ("rectify", "complaint")
    )
    return dict(
        id=r.record_key,
        kind=r.kind,
        site=r.canteen or "",
        date=str(r.first_seen),
        last=str(r.seen_on),
        due=str(r.due_on),
        summary=r.summary,
        level=r.severity,
        status=state,
        late=bool(late),
        task=r.finding_id or "",
        live=not r.name,
        route=engine.ROUTES.get(r.kind, ""),
    )


def matches(row, status):
    active = row["status"] not in CLOSED
    if status == "待跟进":
        return active
    if status == "高风险未结":
        return active and row["level"] == "高"
    if status == "逾期未结":
        return active and row["late"]
    if status == "已销项或恢复":
        return not active
    return not status or row["status"] == status


def _entries(q, selected, now):
    docs = rules.load(selected)
    result = []
    notes = []
    for co, s in selected.items():
        if q.kind and q.kind not in s["kinds"]:
            continue
        if q.view == "messages":
            rows = engine.messages(s, q)
            for entry in rows:
                uid = entry.pop("receiver")
                entry["recipient"] = (
                    (frappe.db.get_value("User", uid, "full_name") or "账号已停用")
                    if uid
                    else "—"
                )
                entry.pop("notification", None)
        else:
            policies = rules.policies(s, now)
            if q.view in ("cycles", "receivers"):
                rows = list(_rule_rows(s, docs, policies, q.view))
            else:
                scoped = dict(s, kinds={q.kind}) if q.kind else s
                events, hints, _ = engine.combine(
                    scoped, now, q.start, docs, policies, live=q.end == now
                )
                notes.extend(s["title"] + " · " + v for v in hints)
                tasks = engine.links(s, events)
                rows = []
                for r in events.values():
                    if getdate(r.first_seen) > q.end or getdate(r.seen_on) < q.start:
                        continue
                    f = tasks.get(r.finding_id)
                    row = _row(s, r, f, now)
                    if (
                        not matches(row, q.status)
                        or q.level
                        and row["level"] != q.level
                    ):
                        continue
                    if q.view == "cases" and not row["task"]:
                        continue
                    rows.append(row)
        for row in rows:
            if q.kind and row["kind"] != q.kind or q.site and row["site"] != q.site:
                continue
            row.update(
                company=co,
                school=s["title"],
                canteen=s["sites"].get(row["site"], "全校"),
                title=rules.KINDS[row["kind"]][0],
            )
            if q.search and not any(
                q.search.lower() in str(row.get(k) or "").lower()
                for k in (
                    "school",
                    "canteen",
                    "title",
                    "summary",
                    "recipient",
                    "receiver",
                    "task",
                    "ref",
                    "id",
                )
            ):
                continue
            result.append(row)
    if q.view not in ("cycles", "receivers"):
        result.sort(
            key=lambda r: (r["date"], r.get("level") == "高", r.get("id", "")),
            reverse=True,
        )
    return result, notes


def stats(rows, selected):
    groups = defaultdict(list)
    days = Counter()
    types = Counter()
    for row in rows:
        groups[row["company"]].append(row)
        days[row["date"]] += 1
        types[row["title"]] += 1
    ranking = []
    for co, items in groups.items():
        opened = [r for r in items if r["status"] not in CLOSED]
        high = sum(v["level"] == "高" for v in opened)
        late = sum(v["late"] for v in opened)
        recurring = sum(
            n > 1 for n in Counter((v["site"], v["kind"]) for v in opened).values()
        )
        ranking.append(
            dict(
                company=co,
                title=selected[co]["title"],
                total=len(items),
                active=len(opened),
                high=high,
                late=late,
                repeat=recurring,
                score=len(opened) + 2 * high + 2 * late,
            )
        )
    return dict(
        count=len(rows),
        active=sum(r["active"] for r in ranking),
        high=sum(r["high"] for r in ranking),
        late=sum(r["late"] for r in ranking),
        review=sum(r["status"] == "待复核" for r in rows),
        closed=sum(r["status"] in CLOSED for r in rows),
        ranking=sorted(ranking, key=lambda v: -v["score"]),
        days=sorted(days.items()),
        types=types.most_common(),
    )


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1):
    q, schools, selected, now = _query(filters)
    rows, notes = _entries(q, selected, now)
    start = max(0, min(cint(page) - 1, (len(rows) - 1) // 20)) * 20
    config = q.view in ACCESS
    return dict(
        filters=q,
        schools=[
            dict(id=k, title=s["title"], area=s["area"]) for k, s in schools.items()
        ],
        sites=selected[q.company]["sites"] if q.company else {},
        kinds={
            k: v[0]
            for k, v in rules.KINDS.items()
            if any(k in s["kinds"] for s in selected.values())
        },
        states=STATES,
        notes=notes[:10],
        total=len(rows),
        page=start // 20 + 1,
        today=str(now),
        refreshed_at=str(now_datetime())[:19],
        stats={} if config else stats(rows, selected),
        rows=rows[start : start + 20],
        ai=bool(
            not config and q.company and not q.search and rows and flow._configured()
        ),
    )


@frappe.whitelist(methods=["GET"])
def editor(company, kind, mode=""):
    c.require(mode in ("school", ""), "入口无效。")
    return rules.preview(company, kind, mode == "school")


@frappe.whitelist(methods=["POST"])
def configure(data, mode=""):
    c.require(mode in ("school", ""), "入口无效。")
    return rules.write(data, mode == "school")


def _one(company, uid, token=None, lock=False):
    s = rules.schools().get(company)
    c.permission(s)
    rules.attach({company: s})
    now = getdate(today())
    event = (
        frappe.db.get_value(rules.EVENT, dict(company=company, record_key=uid), "kind")
        if isinstance(uid, str)
        else None
    )
    c.permission(isinstance(uid, str) and (not event or event in s["kinds"]))
    rows, _, _ = engine.combine(
        s,
        now,
        now - timedelta(days=3660),
        rules.load([company]),
        rules.policies(s, now),
    )
    r = rows.get(uid)
    c.permission(
        r and r.company == company and r.kind in s["kinds"], "请核对学校及预警范围。"
    )
    engine.links(s, {uid: r})
    f = (
        frappe.get_doc(c.FINDING, r.finding_id, for_update=lock)
        if r.finding_id
        else None
    )
    if f:
        c.permission(
            f.company == company and f.canteen == r.canteen and f.docstatus != 2
        )
    c.require(
        token is None or token == engine.version(r, f), "预警已变化，请刷新后重新办理。"
    )
    return s, r, f


def _case(r):
    return frappe._dict(
        name=r.record_key,
        company=r.company,
        canteen=r.canteen,
        finding_id=r.finding_id,
        warning_issue=True,
    )


def _actions(s, r, f):
    rights = s["rights"]
    if r.kind in engine.SHARED or not r.canteen:
        return []
    if not f:
        return ["下发整改"] if "warn_assign" in rights and not r.closed_on else []
    if (
        "warn_review" in rights
        and cases.matches(_case(r), f)
        and f.progress == "待复核"
        and f.assigned_to != frappe.session.user
    ):
        return ["通过", "退回"]
    return []


@frappe.whitelist(methods=["GET"])
def detail(company, uid):
    s, r, f = _one(company, uid)
    actions = _actions(s, r, f)
    reviewer = bool(f and cases.matches(_case(r), f) and "warn_review" in s["rights"])
    result = _row(s, r, f, getdate(today()))
    result.update(
        title=rules.KINDS[r.kind][0],
        school=s["title"],
        canteen=s["sites"].get(r.canteen, "全校"),
        version=engine.version(r, f),
        source=r.origin
        if r.kind not in ("ledger", "safety", "stock")
        else r.origin[:10],
        actions=actions,
        candidates=cases.candidates(_case(r)) if "下发整改" in actions else [],
        deadline=str(f.due_date) if f else "",
        feedback=f.rectification if reviewer else "",
        opinion=f.review_note if reviewer else "",
        photo=bool(reviewer and f.evidence),
    )
    if "warn_cycles" in s["rights"]:
        doc = rules.load([company]).get((company, r.kind))
        result["mode"] = doc.mode if doc else "继承"
    return result


@frappe.whitelist(methods=["POST"])
def image(company, uid, version):
    s, r, f = _one(company, uid, version)
    c.permission("warn_review" in s["rights"] and f and cases.matches(_case(r), f))
    data = alarm_input.picture(None, "整改", f)
    directory._event("查看预警整改照片", uid, "", company)
    return data


@frappe.whitelist(methods=["POST"])
def act(company, uid, version, action, note, assignee="", due=""):
    directory._locked()
    frappe.db.get_value("Company", company, "name", for_update=True)
    s, r, f = _one(company, uid, version, True)
    c.permission(action in _actions(s, r, f))
    note = school_ledgers.clean(note, 250)
    doc = _case(r)
    if action == "下发整改":
        doc.category = {
            "health": "人员与证照",
            "person": "人员与证照",
            "expiry": "库存",
            "stock": "库存",
            "order": "采购与验收",
            "price": "采购与验收",
            "receipt": "采购与验收",
            "menu": "供餐",
        }.get(r.kind, "食品安全")
        doc.title = "预警整改 · " + rules.KINDS[r.kind][0]
        doc.description = (
            f"{doc.title} · {r.due_on} · {uid[:8]}。{note}。请核对并提交说明和照片。"
        )
        f = cases._assign(doc, assignee, due)
        r.finding_id = f.name
        engine.persist(r)
    else:
        if action == "通过":
            alarm_input.picture(None, "整改", f)
        f.progress = "已销项" if action == "通过" else "待整改"
        f.review_note = note
        cases._save(doc, f, True)
    directory._event("预警·" + action, uid, f.name, company)
    return f.name


def ai_report(data):
    q, _, selected, now = _query(data)
    c.permission(
        q.company and q.view not in ACCESS and not q.search and flow._configured()
    )
    rows, _ = _entries(q, selected, now)
    s = selected[q.company]
    c.require(rows and s["sites"], "暂无可解读的预警。")
    st = stats(rows, selected)
    middle = q.start + timedelta(days=((q.end - q.start).days + 1) // 2)
    first = sum(n for day, n in st["days"] if getdate(day) < middle)
    facts = {
        "预警项数": st["count"],
        "待跟进": st["active"],
        "高风险未结": st["high"],
        "逾期未结": st["late"],
        "待复核": st["review"],
        "同食堂同类重复问题组数": st["ranking"][0]["repeat"],
        "前半段首次发现": first,
        "后半段及最后一日首次发现": st["count"] - first,
        **{"类型·" + label: n for label, n in st["types"]},
    }
    return frappe._dict(company=q.company, name=sorted(s["sites"])[0]), dict(
        topic=TOPIC,
        date={k: str(v) for k, v in q.items()},
        period=f"{q.start} 至 {q.end}",
        title="预警风险分析",
        facts=facts,
    )


@frappe.whitelist(methods=["GET"])
def preview(filters):
    site, report = ai_report(filters)
    return dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))


@frappe.whitelist(methods=["POST"])
def analyze(filters, fingerprint, consent):
    c.require(consent == "DeepSeek", "请先预览并确认。")
    site, report = ai_report(filters)
    c.require(
        fingerprint == flow._fingerprint(site, report), "数据已变化，请重新预览。"
    )
    prompt = (
        "根据匿名预警统计，提示重复问题、趋势及具体整改核对建议。重叠指标不能相加，首次发现不一定是发生时间，不能推断违规或代替审核。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
