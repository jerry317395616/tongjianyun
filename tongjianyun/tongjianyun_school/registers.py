"""Additional school records. Never post stock, approve prices or publish images on save."""

import base64
from datetime import date, time
import json
import hashlib
import re
from decimal import Decimal, InvalidOperation
import frappe
from frappe.utils import getdate
from frappe.utils.file_manager import save_file
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_cockpit.access import encode, text
from tongjianyun.tongjianyun_supervision import (
    directory,
    workforce,
    alarm_input,
    regional_board as board,
)
from .access import ENTRY, can, context
from .reports import query

# Label, area, permitted school jobs, corresponding existing policy, form specification.
FOOD = "Page:school-ledgers"
MENU = "DocType:" + c.WEEK
ORDER = "DocType:Purchase Order"
STORE = "Report:Tongjianyun Canteen Inventory Batches"
RULES = {
    "grade": (
        "年级与班级",
        "profile",
        [r.ACADEMIC],
        "DocType:Student Batch Name",
        "年级 班级:batch 学年",
    ),
    "population": (
        "就餐人群类别",
        "profile",
        [r.HEALTH],
        MENU,
        "人群名称 每份系数:qty 适用范围",
    ),
    "plan": (
        "采购计划",
        "purchase",
        [r.BUYER, r.STOCK],
        "DocType:Material Request",
        "计划名称 需用日期:date 食材:food 计划数量:qty 单位",
    ),
    "review": (
        "采购订单评价",
        "purchase",
        [r.BUYER, r.RECEIVER],
        ORDER,
        "订单:order 履约评分:1/2/3/4/5 质量评分:1/2/3/4/5 评价",
    ),
    "binding": (
        "供应品种与折扣",
        "suppliers",
        [r.BUYER],
        "Page:school-supply-rates",
        "供应商:vendor 供应品种:product 基准价:qty 折扣百分比:pct 计价单位 生效日期:date 截止日期:date",
    ),
    "loss": (
        "损耗单",
        "stock",
        [r.STOCK, r.KITCHEN],
        STORE,
        "食材:food 库房:store 损耗量:qty 单位 原因",
    ),
    "issue": (
        "出库申请",
        "stock",
        [r.KITCHEN, r.STOCK],
        STORE,
        "食材:food 库房:store 申请量:qty 单位 用途",
    ),
    "visit": (
        "陪餐计划",
        "service",
        [r.HEALTH, r.SAFETY],
        "Page:meal-companion-booking",
        "餐次:早餐/早点/午餐/午点/晚餐 陪餐人 职务 到场时间:time 地点",
    ),
    "test": (
        "取样记录",
        "safety",
        [r.KITCHEN, r.SAFETY],
        FOOD,
        "食品名称 餐次:早餐/早点/午餐/午点/晚餐 取样时间:time 取样量克:qty 样品编号 取样人",
    ),
    "mealphoto": (
        "晒饭记录",
        "safety",
        [r.SAFETY, r.KITCHEN],
        FOOD,
        "餐次:早餐/早点/午餐/午点/晚餐 菜品名称 拍摄时间:time 记录人",
    ),
    "checks": (
        "从业人员晨午检",
        "safety",
        [r.SAFETY],
        "DocType:" + c.CREDENTIAL,
        "人员:worker 检查类型:晨检/午检 体温℃:temp 结果:通过/异常/未上岗 不合格原因? 处理:无/已暂停上岗/已安排复核/已完成处置",
    ),
    "exam": (
        "培训考核",
        "safety",
        [r.SAFETY],
        "DocType:" + c.TRAINING,
        "培训主题 人员:worker 分数:score 考核结果:合格/不合格/待补考 考核人",
    ),
    "contacts": (
        "短信接收配置",
        "warnings",
        [],
        "Page:school-warnings",
        "通知类别:证照/库存/价格/食材/AI分析/陪餐预约 接收人 联系手机:phone",
    ),
    "panels": (
        "食安看板设置",
        "safety",
        [],
        "DocType:Tongjianyun Meal Safety Check",
        "关注指标:食品留样/陪餐记录/食安检查/监管整改 提醒值:count 触发条件:低于/高于",
    ),
}
APPROVAL = {"loss", "issue", "binding"}
STATIC = {"grade", "population", "binding", "contacts", "panels"}


def spec(kind):
    fields = []
    for entry in RULES[kind][-1].split():
        name, _, typ = entry.partition(":")
        fields.append(
            dict(
                label=name.rstrip("?"),
                required=not name.endswith("?"),
                type=typ or "text",
            )
        )
    return fields


def catalog(ctx):
    return {
        k: dict(
            label=label,
            area=area,
            fields=spec(k),
            review=k in APPROVAL,
            static=k in STATIC,
            image=k in ("checks", "mealphoto", "exam", "test", "loss"),
            approve=ctx.admin or r.DIRECTOR in ctx.roles,
            stock=k in ("loss", "issue") and stock_allowed(ctx),
        )
        for k, (label, area, jobs, policy, _) in RULES.items()
        if ctx.id
        and can(ctx, jobs, policy)
        and (k not in ("checks", "exam") or "Page:school-ledgers" not in ctx.denied)
    }


def check(ctx, kind):
    c.permission(isinstance(kind, str) and kind in catalog(ctx), "无权办理此类本校记录")


def options(ctx, kind):
    types = {f["type"] for f in spec(kind)}
    result = {}
    if "worker" in types:
        reg = workforce._register([ctx.co], ctx.now)
        result["worker"] = {
            worker: reg["employees"][worker].employee_name + " · " + worker
            for site, worker in reg["members"]
            if site == ctx.id
        }
    if "batch" in types:
        result["batch"] = {
            d.name: d.batch_name or d.name
            for d in frappe.get_list(
                "Student Batch Name",
                filters={"company": ctx.co, "disabled": 0},
                fields=["name", "batch_name"],
                limit_page_length=0,
            )
        }
    if "store" in types:
        allowed = set(c.allowed_values("Warehouse")) if not ctx.admin else set()
        result["store"] = {
            w: w
            for w in [ctx.site.raw_warehouse, ctx.site.kitchen_warehouse]
            if w
            and (not allowed or w in allowed)
            and frappe.db.exists(
                "Warehouse", dict(name=w, company=ctx.co, disabled=0, is_group=0)
            )
        }
    if "vendor" in types:
        from tongjianyun.tongjianyun_cockpit.business import suppliers

        ctx.rights = {"vendors"}
        ctx.local = not ctx.admin
        result["vendor"] = (
            {k: v["title"] for k, v in suppliers(ctx).items()}
            if "DocType:Supplier" not in ctx.denied
            and frappe.has_permission("Supplier", "read")
            else {}
        )
    if "order" in types:
        from tongjianyun.tongjianyun_cockpit.business import kitchens

        orders = frappe.get_list(
            "Purchase Order",
            filters=dict(company=ctx.co, docstatus=1, custom_meal_week=["is", "set"], per_received=[">=", 100]),
            fields=["name", "supplier_name", "custom_meal_week"],
            limit_page_length=0,
        )
        sites = kitchens(ctx)
        valid = (
            {
                w.name
                for w in board._rows(
                    c.WEEK,
                    dict(
                        company=ctx.co,
                        name=board._inside({d.custom_meal_week for d in orders}),
                    ),
                    "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
                )
                if board._menu_site(w, sites) == ctx.id
            }
            if orders
            else set()
        )
        result["order"] = {
            d.name: d.name + " · " + (d.supplier_name or "")
            for d in orders
            if d.custom_meal_week in valid
        }
    if types & {"food", "product"}:
        from tongjianyun.ingredient_library import MARKER
        from tongjianyun.tongjianyun_supervision.menu_access import RECIPE_MARK

        key = "food" if "food" in types else "product"
        result[key] = {}
        for marker, policy in [
            (MARKER, "Library:Ingredient"),
            (RECIPE_MARK, "DocType:Item"),
        ]:
            if (
                not frappe.get_meta("Item").has_field(marker)
                or policy in ctx.denied
                or (marker == RECIPE_MARK and key == "food")
            ):
                continue
            for it in frappe.get_list(
                "Item",
                filters={"disabled": 0, marker: 1},
                fields=["name", "item_name", "stock_uom"],
                limit_page_length=0,
            ):
                result[key][it.name] = f"{it.item_name} · {it.stock_uom} · {it.name}"
    return result


def validate(ctx, kind, raw, day):
    import re

    values = {}
    choices = options(ctx, kind)
    for f in spec(kind):
        label, t = f["label"], f["type"]
        v = text(raw.get(label, ""), 140, f["required"])
        if t in choices:
            c.require(v in choices[t], "仅可评价本食堂已全部验收入库的采购订单。" if t == "order" else "请选择本校有效的" + label)
        if "/" in t:
            c.require(v in t.split("/"), "请核对" + label)
        if t in ("qty", "temp", "score", "pct", "count"):
            try:
                n = Decimal(v)
            except InvalidOperation:
                frappe.throw("请填写有效数字")
            c.require(
                n.is_finite()
                and abs(n) <= 100000000
                and n.as_tuple().exponent >= -6
                and (
                    0 < n
                    if t == "qty"
                    else 0 <= n <= 100
                    if t in ("pct", "score")
                    else 0 <= n <= 60
                    if t == "temp"
                    else n >= 0 and int(n) == n
                ),
                "请核对" + label,
            )
        if t == "phone":
            c.require(re.fullmatch(r"1[3-9][0-9]{9}", v), "请填写有效手机号")
        if t in ("date", "time"):
            try:
                (date if t == "date" else time).fromisoformat(v)
            except ValueError:
                frappe.throw("请填写有效日期或时间")
        values[label] = v
    if kind == "checks":
        c.require(
            day == ctx.today and (values["结果"] == "通过" or values["不合格原因"]),
            "请登记当天检查并填写未通过原因",
        )
        c.require(
            (values["结果"] == "异常") == (values["处理"] != "无"),
            "异常检查须选择处理措施",
        )
    if kind == "review":
        order = frappe.db.get_value("Purchase Order", {
            "company": ctx.co, "name": values["订单"], "docstatus": 1,
        }, ["name", "per_received"], as_dict=True, for_update=True)
        c.require(order and float(order.per_received or 0) >= 100,
                  "全部验收入库后才能评价整单。部分到货请先在验收单记录差异。")
    if kind == "binding":
        c.require(values["生效日期"] <= values["截止日期"], "请核对折扣有效期")
        c.require(
            frappe.db.get_value("Item", values["供应品种"], "stock_uom")
            == values["计价单位"],
            "请按供应品种的库存单位计价",
        )
        values["折后单价"] = str(
            round(Decimal(values["基准价"]) * Decimal(values["折扣百分比"]) / 100, 4)
        )
    if kind in ("loss", "issue", "plan"):
        c.require(
            frappe.db.get_value("Item", values["食材"], "stock_uom") == values["单位"],
            "请按库存单位填写",
        )
    return values


def get_record(ctx, key, kind, lock=False):
    check(ctx, kind)
    c.permission(
        frappe.db.exists(ENTRY, dict(ctx.filters, name=text(key, 140, True), kind=kind))
    )
    row = frappe.get_doc(ENTRY, key, for_update=lock)
    c.permission(row.kind == kind and row.company == ctx.co and row.canteen == ctx.id)
    return row


def _attach(doc, image):
    c.require(isinstance(image, str) and len(image) < 5600000, "请上传 4 MB 内的图片")
    try:
        raw = base64.b64decode(image, validate=True)
    except ValueError:
        frappe.throw("图片格式无效")
    content = alarm_input.normalized(raw)
    file = save_file(
        "school-" + frappe.generate_hash(length=16) + ".jpg",
        content,
        ENTRY,
        doc.name,
        is_private=1,
    )
    c.require(
        file.is_private
        and file.attached_to_doctype == ENTRY
        and file.attached_to_name == doc.name,
        "凭证必须独立保存",
    )
    return dict(file=file.name, digest=hashlib.sha256(content).hexdigest())


@frappe.whitelist(methods=["POST"])
def photo(company, canteen, kind, key):
    ctx = context(company, canteen)
    doc = get_record(ctx, key, kind)
    meta = json.loads(doc.payload)
    c.permission(meta.get("file"))
    f = frappe.get_doc("File", meta["file"])
    c.permission(
        f.is_private and f.attached_to_doctype == ENTRY and f.attached_to_name == key
    )
    data = f.get_content()
    c.permission(hashlib.sha256(data).hexdigest() == meta["digest"])
    directory._event("本校查阅图片", key, kind, company)
    return base64.b64encode(data).decode()


def _check_row(ctx, values, day, old):
    worker = values["人员"]
    period = values["检查类型"]
    key = workforce._key(ctx.co, ctx.id, worker, day, period)
    c.require(key == old.get("check", key), "不可修改检查日期、人员或类型")
    doc = workforce._store(
        workforce.CHECK,
        key,
        dict(
            ctx.filters,
            employee=worker,
            check_date=day,
            period=period,
            outcome=values["结果"],
            handling="" if values["处理"] == "无" else values["处理"],
        ),
        old.get("check_version", ""),
    )
    return dict(check=key, check_version=str(doc.modified))


@frappe.whitelist(methods=["POST"])
def save(company, canteen, kind, day, fields, key="", version="", image=""):
    directory._locked()
    ctx = context(company, canteen)
    check(ctx, kind)
    try:
        day = date.fromisoformat(text(day, 10, True))
    except ValueError:
        frappe.throw("请选择有效业务日期")
    c.require(
        kind in STATIC or kind in ("visit", "plan") or day <= ctx.today,
        "实际记录日期不可晚于今天",
    )
    values = validate(ctx, kind, directory._object(fields), day)
    if key:
        doc = get_record(ctx, key, kind, True)
        c.require(
            doc.state in ("在用", "草稿", "已退回") and version == str(doc.modified),
            "状态或版本已更新，请刷新",
        )
        c.permission(
            doc.owner == frappe.session.user or ctx.admin or r.DIRECTOR in ctx.roles
        )
    else:
        doc = frappe.get_doc(
            dict(doctype=ENTRY, **ctx.filters, kind=kind, history="[]", payload="{}")
        )
    old = json.loads(doc.payload)
    who = frappe.session.user
    doc.update(
        dict(
            day=day,
            title=next(iter(values.values())),
            person=who,
            slot=values.get("餐次", ""),
            state="草稿" if kind in APPROVAL else "在用",
        )
    )
    if kind in ("grade", "review", "panels", "population"):
        unique = {
            "grade": "班级",
            "review": "订单",
            "panels": "关注指标",
            "population": "人群名称",
        }[kind]
        c.require(
            not any(
                json.loads(d.payload)["values"][unique] == values[unique]
                for d in board._rows(
                    ENTRY,
                    dict(ctx.filters, kind=kind, state="在用", name=("!=", key)),
                    "payload",
                )
            ),
            "已有同一项目，请修改现有记录",
        )
    data = dict(old, values=values)
    if kind == "checks":
        data.update(_check_row(ctx, values, day, old))
    if not key:
        doc.insert(ignore_permissions=True)
    if image:
        c.require(catalog(ctx)[kind]["image"], "此表无需附件")
        data.update(_attach(doc, image))
    c.require(kind != "mealphoto" or data.get("file"), "请上传晒饭照片")
    doc.payload = encode(data)
    return persist(ctx, doc, "保存")


def persist(ctx, doc, action, note=""):
    log = json.loads(doc.history)
    log.append(
        dict(at=str(ctx.now)[:19], actor=frappe.session.user, action=action, note=note)
    )
    doc.history = encode(log)
    doc.save(ignore_permissions=True)
    directory._event("本校" + RULES[doc.kind][0] + action, doc.name, doc.state, ctx.co)
    return doc.name


@frappe.whitelist(methods=["POST"])
def change(company, canteen, kind, key, version, action, note=""):
    directory._locked()
    ctx = context(company, canteen)
    doc = get_record(ctx, key, kind, True)
    c.require(version == str(doc.modified), "记录已更新，请重新打开")
    actor = frappe.session.user
    admin = ctx.admin or r.DIRECTOR in ctx.roles
    if action in ("审核通过", "退回"):
        c.require(kind in APPROVAL and doc.state == "待审核", "请先提交审核")
        c.permission(
            admin
            and actor not in (doc.owner, doc.person)
            and all(
                h["actor"] != actor
                for h in json.loads(doc.history)
                if h["action"] == "保存"
            ),
            "须由其他负责人独立复核",
        )
        note = text(note, 300, action == "退回")
        if action == "审核通过":
            validate(ctx, kind, json.loads(doc.payload)["values"], getdate(doc.day))
        doc.state = "已审核" if action == "审核通过" else "已退回"
    else:
        c.permission(doc.owner == actor or admin)
        if action == "提交":
            c.require(
                kind in APPROVAL and doc.state in ("草稿", "已退回"), "无法重复提交"
            )
            doc.state = "待审核"
            doc.person = actor
        elif action == "删除草稿":
            c.require(doc.state == "草稿" and kind in APPROVAL, "只可移除未提交的草稿")
            doc.state = "已移除"
        else:
            c.require(
                action == "停用"
                and (
                    (doc.state == "在用" and kind in STATIC | {"visit", "plan"})
                    or (kind == "binding" and doc.state == "已审核")
                ),
                "记录不可停用",
            )
            doc.state = "已停用"
    return persist(ctx, doc, action, note)


def legacy_issues(ctx, requests):
    """Quarantine matching old mobile receipts. A note is never proof of a link."""
    if not requests:
        return {}
    keys = {key.casefold(): key for key in requests}
    found = {}
    # Only original, unlinked mobile corrections in this school and canteen.
    rows = frappe.db.sql("""
        SELECT DISTINCT s.name, s.remarks, s.docstatus, s.posting_date, d.s_warehouse,
               d.item_code, d.uom, d.qty, d.conversion_factor
        FROM `tabTongjianyun Mobile Operation` m
        JOIN `tabStock Entry` s ON s.name=m.reference AND s.company=m.company
        JOIN `tabStock Entry Detail` d ON d.parent=s.name AND d.parenttype='Stock Entry'
        WHERE m.company=%s AND m.canteen=%s AND m.kind='out' AND m.record_type='Stock Entry'
          AND s.docstatus<2 AND s.purpose='Material Issue' AND s.remarks LIKE %s
          AND d.item_code IN %s AND s.posting_date >= %s
    """, (ctx.co, ctx.id, "补录出库 · %", tuple({v["食材"] for day, v in requests.values()}),
          min(day for day, v in requests.values())), as_dict=True)
    for row in rows:
        for word in re.findall(r"[a-zA-Z0-9_-]+", row.remarks or ""):
            key = keys.get(word.casefold())
            if not key:
                continue
            day, v = requests[key]
            if (getdate(row.posting_date) >= getdate(day) and row.s_warehouse == v["库房"]
                    and row.item_code == v["食材"] and row.uom == v["单位"]
                    and row.conversion_factor == 1 and c.decimal(row.qty) == c.decimal(v["申请量"])):
                found.setdefault(key, set()).add(row.name)
    return found


def require_unissued(ctx, docs):
    requests = {}
    for doc in docs:
        data = json.loads(doc.payload)
        c.require(doc.state == "已审核" and not data.get("entry"), "申请未审核或已有出库单，请刷新核对")
        requests[doc.name] = (doc.day, data["values"])
    c.require(not legacy_issues(ctx, requests), "已有疑似补录单，请在学校管理中心的出库申请中核对，避免重复出库。")


def bind_issue(ctx, doc, entry, action):
    data = json.loads(doc.payload)
    c.require(not data.get("entry"), "该申请已有出库单")
    doc.payload = encode(dict(data, entry=entry))
    persist(ctx, doc, action, entry)


@frappe.whitelist(methods=["POST"])
def reconcile_issue(company, canteen, key, version, entry):
    """An operator confirms an existing posting. Never create or post stock here."""
    directory._locked()
    ctx = context(company, canteen)
    c.permission(stock_allowed(ctx))
    doc = get_record(ctx, key, "issue", True)
    data = json.loads(doc.payload)
    c.require(doc.state == "已审核" and str(doc.modified) == version and not data.get("entry"),
              "申请已更新，请刷新核对")
    v = data["values"]
    frappe.get_doc("Warehouse", v["库房"]).check_permission("read")
    entry = text(entry, 140, True)
    c.require(legacy_issues(ctx, {doc.name: (doc.day, v)}).get(doc.name) == {entry},
              "未找到唯一匹配的补录出库单，请先核对历史凭证")
    stock = frappe.get_doc("Stock Entry", entry, for_update=True)
    stock.check_permission("read")
    c.require(stock.company == ctx.co and stock.docstatus == 1 and len(stock.items) == 1,
              "仅支持核对已提交的单行补录出库单")
    from tongjianyun.tongjianyun_mobile.stock import seal
    original = frappe.db.get_value("Tongjianyun Mobile Operation",
        dict(ctx.filters, kind="out", reference=entry, record_type="Stock Entry"), "payload", order_by="creation asc")
    result = json.loads(original)["result"]
    c.require(not result.get("issues") and result.get("seal") == seal(stock), "补录凭证已变更或关联，请核对")
    for raw in frappe.get_all(ENTRY, filters=dict(company=ctx.co, kind="issue", state="已审核"),
                              pluck="payload"):
        c.require(json.loads(raw).get("entry") != entry, "该补录单已关联其他申请")
    bind_issue(ctx, doc, entry, "人工核对并关联历史出库")
    return entry


def records(ctx, kind, q):
    filters = dict(ctx.filters, kind=kind, state=("not in", ["已移除", "已停用"]))
    if kind not in STATIC:
        filters.update(day=("between", [q.start, q.end]))
    result = []
    for d in board._rows(
        ENTRY, filters, "name title day owner person payload modified state history"
    ):
        data = json.loads(d.payload)
        values = data["values"]
        result.append(
            dict(
                key=d.name,
                day=str(d.day),
                state=d.state,
                owner=d.person,
                version=str(d.modified),
                edit=(
                    ctx.admin
                    or r.DIRECTOR in ctx.roles
                    or d.owner == frappe.session.user
                ),
                self_review=frappe.session.user in (d.person, d.owner)
                or any(
                    h["actor"] == frappe.session.user and h["action"] == "保存"
                    for h in json.loads(d.history)
                ),
                values=values,
                history=json.loads(d.history),
                image=bool(data.get("file")),
                stock=bool(data.get("entry")),
                stock_status="已生成出库单" if data.get("entry") else "",
            )
        )
    if kind == "issue":
        candidates = legacy_issues(ctx, {
            r["key"]: (r["day"], r["values"]) for r in result if r["state"] == "已审核" and not r["stock"]
        })
        for row in result:
            matches = candidates.get(row["key"])
            if matches:
                row["stock_status"] = "待核对补录"
                if len(matches) == 1 and stock_allowed(ctx):
                    name = next(iter(matches))
                    if frappe.has_permission("Stock Entry", "read", doc=name):
                        row["candidate"] = name
    return sorted(result, key=lambda row: row["version"], reverse=True)


@frappe.whitelist(methods=["GET", "POST"])
def read(company, canteen, kind, start, end, action=""):
    ctx = context(company, canteen)
    check(ctx, kind)
    if action:
        c.require(
            action in ("打印", "导出") and frappe.request.method == "POST",
            "请使用正式导出入口",
        )
        directory._event("本校" + RULES[kind][0] + action, ctx.id, kind, ctx.co)
    return dict(
        rows=records(ctx, kind, query(ctx, start, end, kind)),
        options=options(ctx, kind),
    )


def stock_allowed(ctx):
    return bool(
        ctx.id
        and can(ctx, [r.STOCK], STORE, "DocType:Stock Entry")
        and frappe.has_permission("Stock Entry", "read")
        and frappe.has_permission("Stock Entry", "create")
    )


@frappe.whitelist(methods=["POST"])
def stock_draft(company, canteen, kind, key, version):
    directory._locked()
    ctx = context(company, canteen)
    c.permission(kind in ("issue", "loss") and stock_allowed(ctx))
    doc = get_record(ctx, key, kind, True)
    c.require(doc.state == "已审核", "请先完成独立审核")
    data = json.loads(doc.payload)
    if data.get("entry"):
        saved = frappe.get_doc("Stock Entry", data["entry"])
        saved.check_permission("read")
        c.permission(saved.company == company)
        return saved.name
    c.require(version == str(doc.modified), "申请已更新，请重新核对")
    if kind == "issue":
        require_unissued(ctx, [doc])
    v = validate(ctx, kind, data["values"], getdate(doc.day))
    store = v["库房"]
    frappe.get_doc("Warehouse", store).check_permission("read")
    amount = v["申请量" if kind == "issue" else "损耗量"]
    stock = frappe.new_doc("Stock Entry")
    stock.update(
        dict(
            company=ctx.co,
            stock_entry_type="Material Issue",
            purpose="Material Issue",
            from_warehouse=store,
            posting_date=ctx.today,
            remarks=f"{RULES[kind][0]} {doc.name} · {v.get('原因') or v.get('用途')}",
        )
    )
    stock.append(
        "items",
        dict(
            item_code=v["食材"],
            qty=float(amount),
            uom=v["单位"],
            stock_uom=v["单位"],
            s_warehouse=store,
            conversion_factor=1,
        ),
    )
    stock.set_missing_values()
    stock.insert()
    c.require(
        stock.docstatus == 0
        and stock.company == company
        and len(stock.items) == 1
        and stock.items[0].item_code == v["食材"]
        and stock.items[0].s_warehouse == store
        and Decimal(str(stock.items[0].qty)) == Decimal(amount),
        "请核对出库草稿及数量精度",
    )
    bind_issue(ctx, doc, stock.name, "生成出库草稿")
    return stock.name
