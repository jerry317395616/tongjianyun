"""Only run against an installed, disposable test site. Every fixture rolls back."""

import json
import pytest
import frappe
from frappe.utils import today, now_datetime
from tongjianyun.tests.test_cockpit import kitchen as kitchen
from tongjianyun.tests.test_family_center import seed, picture
from tongjianyun.tests.test_regional_complaints import _account
from tongjianyun.tongjianyun_mobile import api, access as a, journal, stock
from tongjianyun.tongjianyun_cockpit import devices


def payload(kitchen, k, **kwargs):
    co, site = kitchen
    return dict(
        user=a.scoped_user(),
        uid=frappe.generate_hash(length=22),
        kind=k,
        company=co,
        canteen=site,
        day=today(),
        **kwargs,
    )


def test_panels(kitchen):
    assert frappe.get_doc("Page", "mobile-work").is_permitted()
    assert api.options()["user"] == a.scoped_user()
    actions = api.home(*kitchen)["actions"]
    assert set(actions) == set(a.LABELS)
    for k in actions:
        assert api.panel(*kitchen, k)["date"] == today()


def test_role_boundary(kitchen):
    co, site = kitchen
    p = payload(kitchen, "mealphoto")
    outsider = _account("other-school", a.r.KITCHEN)
    kitchen_user = _account(co, a.r.KITCHEN)
    for u in ("Guest", outsider):
        frappe.set_user(u)
        with pytest.raises(frappe.PermissionError):
            api.home(co, site)
    frappe.set_user(kitchen_user)
    assert "request" in api.home(*kitchen)["actions"]
    with pytest.raises(frappe.PermissionError):
        api.panel(*kitchen, "food")
    with pytest.raises(frappe.PermissionError):
        api.submit(p)


def test_retry_and_image(kitchen):
    d = payload(
        kitchen,
        "mealphoto",
        fields={
            "餐次": "早餐",
            "菜品名称": "米粥",
            "拍摄时间": "00:00",
            "记录人": "记录人",
        },
        photo=picture(),
    )
    r = api.submit(d)
    assert api.submit(json.dumps(d))["duplicate"]
    assert len(api.panel(*kitchen, "mealphoto")["rows"]) == 1
    assert api.image(*kitchen, "mealphoto", r["id"])
    with pytest.raises(frappe.ValidationError):
        api.submit(dict(d, photo=""))
    assert frappe.db.count(a.DT, dict(canteen=kitchen[1])) == 1


def test_ledger(kitchen):
    d = payload(
        kitchen,
        "清洗消毒",
        entry=["00:00", "餐厅", "高温", "15分钟", "正常", "检查员"],
        photo=picture(),
    )
    api.submit(d)
    prior = api.panel(*kitchen, "清洗消毒")["previous"]
    assert prior["photo"] and prior["entries"][0][1] == "餐厅"
    with pytest.raises(frappe.ValidationError):
        api.submit(dict(d, uid=frappe.generate_hash(length=22)))
    assert api.image(*kitchen, "清洗消毒", prior["id"])


@pytest.mark.parametrize("kind", list(a.CONTROLS))
def test_food_safety(kitchen, kind):
    from tongjianyun.canteen_ops import service_flow as flow

    seed(
        flow.SERVICE,
        company=kitchen[0],
        canteen=kitchen[1],
        week_start=flow.monday_of(today()),
        workflow_state="供餐执行中",
        service_mode="自主经营",
        docstatus=0,
    )
    p = api.panel(*kitchen, kind)
    r = api.submit(
        payload(
            kitchen,
            kind,
            note="逐项现场记录",
            checks={x: dict(result="正常") for x in p["controls"]},
        )
    )
    assert api.panel(*kitchen, kind)["rows"][0]["id"] == r["id"]


def test_scale(kitchen):
    co, site = kitchen
    ctx = a.context(*kitchen, "count")
    event = dict(
        title="食材",
        purpose="盘点",
        kg=2.5,
        gross_kg=3,
        tare_kg=0.5,
        stable=True,
        reference="ingredient",
    )
    for event2 in [dict(event, stable=False), dict(event, tare_kg=1)]:
        with pytest.raises(frappe.ValidationError):
            devices.measure("智能电子秤", {}, event2)
    devices.measure("智能电子秤", {}, event)
    dev = seed(
        journal.DEVICE,
        company=co,
        canteen=site,
        kind="智能电子秤",
        enabled=1,
        payload='{"ttl":90}',
    )
    rid = seed(
        journal.READING,
        company=co,
        canteen=site,
        kind="智能电子秤",
        device=dev,
        observed=now_datetime(),
        day=today(),
        payload=json.dumps(event),
    )
    ctx.proofs = []
    data = dict(qty=2500, reading=rid)
    assert not journal.recent(ctx)["weights"][0]["used"]
    with pytest.raises(frappe.ValidationError):
        journal.weigh(ctx, data, "出库", "ingredient", "克")
    with pytest.raises(frappe.ValidationError):
        journal.weigh(ctx, data, "盘点", "other", "克")
    with pytest.raises(frappe.ValidationError):
        journal.weigh(ctx, dict(data, qty=5), "盘点", "ingredient", "克")
    assert journal.weigh(ctx, data, "盘点", "ingredient", "克") == 2500
    assert journal.recent(ctx)["weights"][0]["used"]
    with pytest.raises(frappe.ValidationError):
        journal.weigh(ctx, data, "盘点", "ingredient", "克")


def test_documents(kitchen):
    if not frappe.db.exists("Warehouse Type", "Transit"):
        frappe.get_doc(dict(doctype="Warehouse Type", name="Transit")).insert()
    year = today()[:4]
    if not frappe.db.exists("Fiscal Year", year):
        frappe.get_doc(
            dict(
                doctype="Fiscal Year",
                year=year,
                year_start_date=year + "-01-01",
                year_end_date=year + "-12-31",
            )
        ).insert()
    for typ in ("Material Receipt", "Material Issue"):
        if not frappe.db.exists("Stock Entry Type", typ):
            frappe.get_doc(
                dict(doctype="Stock Entry Type", name=typ, purpose=typ)
            ).insert()
    co = (
        frappe.get_doc(
            dict(
                doctype="Company",
                company_name="Mobile Test" + frappe.generate_hash(length=6),
                abbr="M" + frappe.generate_hash(length=4),
                default_currency="CNY",
                country="China",
                create_chart_of_accounts_based_on="Standard Template",
                chart_of_accounts="Standard",
            )
        )
        .insert()
        .name
    )
    wh = frappe.db.get_value("Warehouse", dict(company=co, is_group=0), "name")
    site = seed(
        a.c.CANTEEN,
        company=co,
        canteen_name="Test",
        service_mode="自主经营",
        disabled=0,
        raw_warehouse=wh,
    )

    def send(k, **kwargs):
        return api.submit(
            dict(
                user=a.scoped_user(),
                uid=frappe.generate_hash(length=22),
                kind=k,
                company=co,
                canteen=site,
                day=today(),
                **kwargs,
            )
        )

    def panel(k):
        return api.panel(co, site, k)

    v = panel("request")
    assert v["foods"] and wh in v["stores"]
    code = next(iter(v["foods"]))
    rows = [dict(code=code, qty="3", rate="5", unit=v["foods"][code]["unit"])]
    inputs = dict(store=wh, lines=rows, reason="测试用")
    frappe.db.set_value("Item", code, "valuation_rate", 5)
    u = _account(co, a.r.KITCHEN)
    frappe.set_user(u)
    req = send("request", **inputs, due=today())
    assert req["id"] == panel("request")["rows"][0]["id"]
    with pytest.raises(frappe.PermissionError):
        stock.guard(frappe.get_doc(a.MR, req["id"]))
    assert send("issue", **inputs)["id"] == panel("issue")["rows"][0]["id"]
    frappe.set_user("Administrator")
    row = panel("request")["rows"][0]
    send("request", op="复核提交", job=row["job"], version=row["version"])
    assert frappe.db.get_value(a.MR, req["id"], "docstatus") == 1
    from tongjianyun.canteen_ops.request_board import detail
    assert detail(req["id"]).source == "现场申购"
    doc = frappe.get_doc(a.MR, req["id"])
    assert stock.is_mobile_request(doc)
    doc.items[0].qty += 1
    assert not stock.is_mobile_request(doc)
    assert not stock.is_mobile_request(frappe.copy_doc(doc))
    with pytest.raises(frappe.ValidationError):
        send("out", **inputs, photo=picture())
    for k in ("in", "count"):
        result = send(k, **inputs, photo=picture())
        assert panel(k)["rows"][0]["id"] == result["id"]
        assert api.image(co, site, k, result["id"])


def test_sample_and_companion(kitchen):
    from tongjianyun.canteen_ops import meal_operations as ops, service_flow as flow

    co, site = kitchen
    seed(
        flow.SERVICE,
        company=co,
        canteen=site,
        week_start=flow.monday_of(today()),
        workflow_state="成品交接中",
        service_mode="园外供餐",
        docstatus=0,
    )
    pub = frappe.get_doc(
        dict(doctype=ops.PUBLIC, company=co, canteen=site, docstatus=1)
    )
    pub.name = frappe.generate_hash(length=20)
    pub.db_insert()
    meal = pub.append(
        "meals",
        dict(meal_type="早餐", menu="南瓜粥", service_date=today(), docstatus=1),
    )
    meal.db_insert()
    source = seed(
        ops.DELIVERY,
        company=co,
        canteen=site,
        service_date=today(),
        meal_type="早餐",
        docstatus=1,
        result="接收",
        publication=pub.name,
    )
    data = dict(slot="早餐", source=source, time="00:00", photo=picture())
    assert api.panel(co, site, "sample")["sources"]
    for kind, fields in [
        ("sample", dict(dish="南瓜粥", weight="150", place="A")),
        ("visit", dict(attested=1, evaluation="满意", feedback="现场记录")),
    ]:
        r = api.submit(payload(kitchen, kind, **data, **fields))
        assert api.panel(co, site, kind)["rows"][0]["photo"]
        assert api.image(co, site, kind, r["id"])


def test_visitor_photo(kitchen):
    from tongjianyun.tongjianyun_mobile import field

    co, site = kitchen
    key = seed(
        field.cal.BOOKING,
        company=co,
        canteen=site,
        stage="已签到",
        checked_at=now_datetime(),
        meal_date=today(),
        meal_type="早餐",
        applicant="Administrator",
    )
    data = payload(kitchen, "visit", booking=key, photo=picture())
    assert "待本人" in api.submit(data)["state"]
    assert not frappe.db.exists(a.c.COMPANION, dict(canteen=site))
    with pytest.raises(frappe.ValidationError):
        api.submit(dict(data, uid=frappe.generate_hash(length=22)))
    related = seed(
        a.c.COMPANION,
        company=co,
        canteen=site,
        meal_date=today(),
        meal_type="早餐",
        companion="Administrator",
        docstatus=1,
    )
    doc = frappe.get_doc(a.c.COMPANION, related)
    field.finish_visit(frappe.get_doc(field.cal.BOOKING, key), doc)
    assert doc.photo and journal.photo(doc, doc.photo)
