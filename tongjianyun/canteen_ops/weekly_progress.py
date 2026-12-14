"""Role-scoped workbench projection of the existing weekly service tracker."""
from datetime import timedelta

import frappe
from frappe.utils import flt, getdate

from tongjianyun.canteen_ops import class_desk, common as c, home_tasks
from tongjianyun.canteen_ops import meal_operations as ops, service_flow as flow

# A task can contribute to one node only. Other work may run in parallel.
INDOOR = (
    ("plan", "食谱编排", "保健医生", ("编排周食谱",)),
    ("publish", "审核公示", "园务负责人", ("审核食谱与公示",)),
    ("request", "采购申请", "库管 · 采购", ("库存核对与采购申请",)),
    ("order", "询价下单", "采购员", ("下单与供应商报价",)),
    ("delivery", "配送验收", "验收 · 库管", ("分批配送与验收入库",)),
    ("serve", "供餐日结", "厨房 · 库管", ("厨房执行与日结", "随餐登记")),
    ("close", "核销归档", "库管 · 会计", ("本周核验", "对账与财务")),
)
OUTSIDE = (
    ("publish", "菜单公示", "保健医生", ("登记并公示供餐方菜单",)),
    ("delivery", "成品交接", "验收员", ("到园成品交接",)),
    ("serve", "随餐登记", "保健 · 教师", ("随餐登记",)),
    ("close", "对账归档", "会计 · 园务", ("本周核验", "对账与财务")),
)
SAFETY = ("safety", "食安整改", "食品安全员", ("安全检查与整改",))
PARENT_STAGE = {
    "准备中": "plan", "周食谱编排中": "plan", "待食谱审核": "publish",
    "待供餐方食谱公示": "publish", "待库存核对": "request", "采购与备料中": "order",
    "成品交接中": "delivery", "供餐执行中": "serve",
}


def _node(spec, steps):
    key, title, role, names = spec
    groups = [steps[name] for name in names]
    owners = [p for group in groups for p in group["tracking"]["people"]]
    dates = [group["tracking"]["planned"] for group in groups if group["tracking"]["planned"]]
    return dict(key=key, title=title, role=role, owners=list(dict.fromkeys(owners)),
                planned=min(dates, default=None), groups=groups, mine=[], waiting=[],
                issues=[], state="unknown", label="暂无可见记录")


def _mark(node, state, label):
    node.update(state=state, label=label)


def _ratio(node, done, total, unit, *, complete=True):
    if not total:
        return
    node.update(done=done, total=total, unit=unit)
    state = "done" if done == total and complete else "active" if done else "pending"
    _mark(node, state, f"{done}/{total} {unit}")


def _shipping(node, rows, facts):
    orders = [d for d in rows[flow.ORDER] if d.docstatus == 1]
    batches = [d for d in rows[c.DELIVERY] if d.get("progress") != "拒接"]
    accepted = {d.delivery for d in rows[c.RECEIVING] if d.docstatus == 1 and d.get("delivery") and d.get("purchase_receipt")}
    outstanding = any(d.get("per_received") is None or flt(d.per_received) < 100 for d in orders)
    if batches:
        _ratio(node, sum(b.name in accepted for b in batches), len(batches), "批入库", complete=not outstanding)
        if outstanding and node["done"] == len(batches):
            _mark(node, "active", "仍有订单未收齐")
    elif orders:
        _ratio(node, sum(flt(d.get("per_received")) >= 100 for d in orders), len(orders), "单收齐")
    if facts.get("拒收记录"):
        node["issues"].append(f'本周有 {facts["拒收记录"]} 行拒收记录，请核对处理结果。')


def _evidence(nodes, rows, facts, external):
    menu = next(iter(rows[c.WEEK]), None)
    parent = next(iter(rows[flow.SERVICE]), None)
    published = any(d.docstatus == 1 for d in rows[ops.PUBLIC])
    publish = nodes["publish"]
    if published and (external or not menu or menu.docstatus == 1):
        updated = any((d.get("public_revision") or 0) > 1 for d in rows[ops.PUBLIC] if d.docstatus == 1)
        _mark(publish, "done", "已更新" if updated else "已公示")
    elif facts.get("公示撤回") and not rows[ops.PUBLIC]:
        publish["issues"].append("原公示已撤回，请核对后重新公示。")
    elif rows[ops.PUBLIC] or (menu and menu.docstatus == 1):
        _mark(publish, "pending", "待确认发布" if rows[ops.PUBLIC] else "待公示")
    elif menu and menu.get("review_pending"):
        _mark(publish, "pending", "待审核")

    if external:
        _ratio(nodes["delivery"], *facts.get("外送餐次", (0, 0)), "餐接收")
        if any(d.get("result") in ("拒收", "部分拒收") for d in rows[ops.DELIVERY]):
            nodes["delivery"]["issues"].append("存在拒收记录，请核对补送情况。")
        records = [d for dt in (c.SAMPLE, c.COMPANION, ops.HANDOVER, ops.FEEDBACK) for d in rows[dt]]
        _ratio(nodes["serve"], sum(d.docstatus == 1 for d in records), len(records), "份已交", complete=False)
    else:
        plan = nodes["plan"]
        if menu:
            if facts.get("编排周食谱"):
                _mark(plan, "done", "已完成" if menu.docstatus == 1 else "已送审")
            else:
                _mark(plan, "active", "编排中")
        requests, orders = rows[flow.REQUEST], rows[flow.ORDER]
        _ratio(nodes["request"], sum(d.docstatus == 1 for d in requests), len(requests), "单通过")
        unplaced = any(d.docstatus == 1 and d.get("per_ordered") is not None and flt(d.per_ordered) < 100
                       for d in requests)
        _ratio(nodes["order"], sum(d.docstatus == 1 for d in orders), len(orders), "单确认", complete=not unplaced)
        if orders and unplaced and nodes["order"]["done"] == len(orders):
            _mark(nodes["order"], "active", "需求未全下单")
        if not orders and (rows[flow.RFQ] or rows[flow.QUOTE]):
            _mark(nodes["order"], "active", "询价中")
        _shipping(nodes["delivery"], rows, facts)
        if facts.get("库存覆盖") and not any(rows[dt] for dt in (flow.REQUEST, flow.ORDER, flow.RFQ, c.DELIVERY)):
            for key in ("request", "order", "delivery"):
                _mark(nodes[key], "skip", "库存覆盖")
        _ratio(nodes["serve"], *facts.get("供餐日", (0, 0)), "天日结")

    close = nodes["close"]
    if parent and parent.get("workflow_state"):
        state = parent.workflow_state
        location = PARENT_STAGE.get(state, "close")
        if location == "plan" and external:
            location = "publish"
        nodes[location]["current_stage"] = True
        if location == "close":
            _mark(close, "done" if parent.docstatus == 1 and state == "已归档" else "active", state)
        else:
            if nodes[location]["state"] == "unknown":
                _mark(nodes[location], "pending", state)
            if parent.get("return_reason"):
                nodes[location]["issues"].append("退回意见 · " + str(parent.return_reason)[:120])
        if parent.get("archive_recheck"):
            close["issues"].append("归档依据有变化，请重新核验。")
    if close["state"] == "unknown" and facts.get("本周核验"):
        _mark(close, "active", "已核销")
    if close["state"] == "unknown" and any(rows[dt] for dt in (c.STATEMENT, flow.INVOICE, c.VOUCHER)):
        _mark(close, "active", "财务核对中")
    for dt, key in ((flow.REQUEST, "request"), (flow.ORDER, "order"), (c.DELIVERY, "delivery")):
        if key in nodes and dt in facts.get("partial", ()) and nodes[key]["state"] == "done":
            _mark(nodes[key], "active", "可见单据已办")
    if rows[ops.SAFETY]:
        _mark(nodes["safety"], "active", f'{len(rows[ops.SAFETY])} 份检查')


def _task_location(task, pairs, external):
    action = task["action"]
    if action.get("kind") == "new" and action.get("doctype") == ops.PUBLIC:
        return "publish"  # already scoped to this week by _week_evidence
    source = flow.action_source(action)
    if source not in pairs:
        return None
    dt = source[0]
    if action["kind"] in ("handover", "handovers"):
        return "delivery"
    if action["kind"] in ("kitchen", "sample"):
        return "serve"
    if dt == flow.ORDER and ("配送" in task["title"] or "到货" in task["title"]):
        return "delivery"
    if dt == c.WEEK:
        if action.get("item") == "inquiry":
            return "order"
        if action.get("item") == "warehouse":
            return "serve"
        if action.get("view") == "preparation" or task.get("group") == "stock":
            return "request"
        if "核销" in task["title"]:
            return "close"
        if "审核" in task["title"] or "公示" in task["title"] or "发布" in task["title"]:
            return "publish"
    if dt == flow.SERVICE:
        if "公示" in task["title"]:
            return "publish"
        return PARENT_STAGE.get(pairs[source], "close") if pairs[source] != "准备中" or not external else "publish"
    return pairs[source]


def _finish(node, today):
    issues = node["issues"]
    for group in node["groups"]:
        if group["status"] == "退回待修改":
            issues.append("食谱已退回，修改后请重新送审。")
        for ref in group["records"]:
            if ref["doctype"] == flow.ORDER and ref.get("overdue"):
                continue  # Arrival risks are shown with the incoming batches.
            if ref["doctype"] == flow.SERVICE:
                continue  # Apply a return to its actual stage, not the archive.
            if ref.get("overdue") or ref["doctype"] == c.FINDING:
                if ref.get("reason"):
                    issues.append(ref["reason"])
            if ref["doctype"] == c.DELIVERY and ref.get("reason"):
                if "拒接" in ref["reason"] or (ref.get("planned") or today) < today:
                    issues.append(ref["reason"])
    for task in node["mine"] + node["waiting"]:
        if task.get("deadline") and task.get("date") and task["date"] < today:
            issues.append(task["title"] + "已过计划日，请核对。")
    if node["state"] == "skip":
        node.update(mine=[], waiting=[], issues=[])
        return
    if issues:
        node.update(state="issue", label="需核对", issues=list(dict.fromkeys(issues)))
    elif node["mine"] and node["state"] in ("unknown", "done"):
        _mark(node, "pending", "待我处理")
    elif node["waiting"] and node["state"] == "unknown":
        _mark(node, "active", "等待交接")
    elif node["state"] == "unknown" and node["planned"] and node["planned"] > today:
        _mark(node, "later", "未开始")
    elif node["state"] == "unknown" and any(g["tracking"]["attention"] for g in node["groups"]):
        _mark(node, "pending", "待跟进")


def _result(nodes, monday):
    items = list(nodes.values())
    target = min(items, key=lambda n: (
        not n["mine"], not n["issues"], not n["waiting"],
        not (n.get("current_stage") and n["state"] not in ("done", "skip")),
        n["state"] not in ("pending", "active"), n["state"] != "later",
        n["mine"][0].get("priority", 30) if n["mine"] else 30,
    ))
    if all(n["state"] in ("unknown", "done", "skip") for n in items):
        target = next((n for n in reversed(items) if n["state"] == "done"), items[0])
    return dict(week=str(monday), end=str(monday + timedelta(days=6)), focus=target["key"], nodes=items)


def project(rows, facts, steps, mine, waiting, monday, today, external):
    by_title = {s["title"]: s for s in steps}
    stages = OUTSIDE if external else INDOOR
    nodes = {spec[0]: _node(spec, by_title) for spec in (*stages, SAFETY)}
    _evidence(nodes, rows, facts, external)
    if not external:
        for group in nodes["order"]["groups"]:
            for ref in group["records"]:
                if ref["doctype"] == flow.ORDER and ref.get("overdue") and ref.get("reason"):
                    nodes["delivery"]["issues"].append(ref["name"] + " · " + ref["reason"])
    pairs = {}
    for key, node in nodes.items():
        for group in node["groups"]:
            for ref in group["records"]:
                pairs.setdefault((ref["doctype"], ref["name"]), key)
    for parent in rows[flow.SERVICE]:
        pairs[flow.SERVICE, parent.name] = parent.get("workflow_state")
    for bucket, tasks in (("mine", mine), ("waiting", waiting)):
        for task in tasks:
            key = _task_location(task, pairs, external)
            if key in nodes:
                nodes[key][bucket].append(task)
    for node in nodes.values():
        _finish(node, today)
        if node["key"] == "serve" and node["state"] == "pending" and not node["mine"] and str(monday) > today:
            _mark(node, "later", "未开始")
    return _result(nodes, monday)


def _classes(canteen, monday):
    # Do not request the staff service tracker for a select-only teacher.
    site = class_desk.site_for_user(canteen)
    days = [monday + timedelta(days=i) for i in range(7)]
    groups = {str(day): class_desk.classes(site, day) for day in days}
    nodes = {}
    for key, dt, label in (("handover", ops.HANDOVER, "特殊餐交接"), ("feedback", ops.FEEDBACK, "进餐反馈")):
        if not frappe.has_permission(dt, "read"):
            continue
        assigned = sorted({g for values in groups.values() for g in values})
        filters = dict(company=site.company, canteen=site.name, service_date=["between", [days[0], days[-1]]],
                       student_group=["in", assigned], docstatus=["<", 2])
        rows = home_tasks.visible(dt, filters, ["name", "service_date", "student_group", "docstatus"]) if assigned else []
        group = dict(title=label, instruction="按已授权班级核对本周登记记录。", role="班级教师",
                     tracking=dict(people=[], planned=None), records=[])
        node = _node((key, label, "班级教师", (label,)), {label: group})
        nodes[key] = node
        for row in rows:
            if row.student_group not in groups.get(str(row.service_date), ()) or not frappe.has_permission(dt, "read", doc=row.name):
                continue
            group["records"].append(dict(doctype=dt, name=row.name, label=label, detail=f"{row.service_date} · {row.student_group}",
                                         status="已提交" if row.docstatus else "草稿"))
            if not row.docstatus and frappe.has_permission(dt, "write", doc=row.name):
                node["mine"].append(dict(title=f"{row.student_group} · {label}", action=home_tasks.form(dt, row.name, "继续填写")))
        refs = group["records"]
        _ratio(node, sum(r["status"] == "已提交" for r in refs), len(refs), "份已交", complete=False)
    return _result(nodes, monday) if nodes else dict(nodes=[])


@frappe.whitelist(methods=["GET"])
def snapshot(canteen: str, week: str):
    """Same school/week/document checks as the source flow. Never create missing records here."""
    c.permission(frappe.session.user != "Guest" and not c.restricted_supplier())
    if class_desk.enabled():
        return _classes(canteen, flow.monday_of(week))
    c.permission(frappe.session.user == "Administrator" or frappe.get_cached_value("User", frappe.session.user, "user_type") == "System User")
    site, monday, rows, facts, steps, mine, waiting = flow._week_evidence(canteen, week)
    return project(rows, facts, steps, mine, waiting, monday, str(getdate()), site.service_mode == "园外供餐")
