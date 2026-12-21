import frappe
import pytest
from frappe.utils import today
from tongjianyun import business_roles as r
from tongjianyun.tests.test_cockpit import kitchen as kitchen
from tongjianyun.tests.test_regional_complaints import _account
from tongjianyun.tongjianyun_school import access as a, api, reports, registers as reg


def test_catalog(kitchen):
    co, site = kitchen
    assert co in [d["name"] for d in api.options()["schools"]]
    model = api.dashboard(co, site)
    assert len(model["areas"]) == 13
    assert len(model["registers"]) >= 14
    for views in model["reports"].values():
        assert not set(views).intersection(model["registers"])
    assert len(model["safety"]) == 4
    assert api.plans(co, site, today(), today()) == []
    with pytest.raises(frappe.PermissionError):
        api.dashboard(co, "unassigned")
    with pytest.raises(frappe.PermissionError):
        api.dashboard("other", site)


def test_sources(kitchen):
    co, site = kitchen
    for group in reports.catalog(a.context(co, site)).values():
        for view in group:
            data = reports.read(co, site, view, today(), today())
            assert data["rows"] == []
    with pytest.raises(frappe.ValidationError):
        reports.read(co, site, "month", "2025-01-01", "2025-04-13")


def test_forms(kitchen):
    for kind in reg.RULES:
        assert reg.read(*kitchen, kind, today(), today())["rows"] == []


def test_checklist(kitchen):
    fields = {"关注指标": "食品留样", "提醒值": "1", "触发条件": "低于"}
    key = reg.save(*kitchen, "panels", today(), fields)
    assert api.safety(a.context(*kitchen), today())[0]["warn"]
    row = reg.read(*kitchen, "panels", today(), today())["rows"][0]
    assert row["key"] == key and row["values"] == fields
    with pytest.raises(frappe.ValidationError):
        reg.change(*kitchen, "panels", key, "stale", "停用")
    reg.change(*kitchen, "panels", key, row["version"], "停用")
    assert not api.safety(a.context(*kitchen), today())[0]["warn"]
    with pytest.raises(frappe.ValidationError):
        reg.save(
            *kitchen,
            "mealphoto",
            today(),
            {"餐次": "午餐", "菜品名称": "米饭", "拍摄时间": "12:20", "记录人": "测试"},
        )


def test_school_access(kitchen):
    co, site = kitchen
    other = _account("other", r.BUYER)
    teacher = _account(co, r.TEACHER)
    for name in (teacher, other, "Guest"):
        frappe.set_user(name)
        if name == teacher:
            ctx = a.context(co, site)
            assert "people" not in ctx.areas
            assert "checks" not in reg.catalog(ctx)
            assert not api.buyer(ctx)
            with pytest.raises(frappe.PermissionError):
                reports.read(co, site, "month", today(), today())
        else:
            with pytest.raises(frappe.PermissionError):
                a.context(co, site)
        with pytest.raises(frappe.PermissionError):
            reg.read(co, site, "checks", today(), today())


def test_totals():
    rows = [
        dict(
            day="2026-01-01",
            people=10,
            planned=100,
            actual=8,
            used=88,
            invalid=False,
            missing=0,
            meals=[{}],
        ),
        dict(
            day="2026-01-02",
            people=20,
            planned=110,
            actual=None,
            used=None,
            invalid=False,
            missing=0,
            meals=[{}],
        ),
    ]
    assert reports.cost_grid(rows, "month")["rows"][0] == [
        "2026-01",
        30,
        "210.00",
        "7.00",
        1,
        8,
        "88.00",
        "11.00",
    ]
    rows[1]["missing"] = 1
    assert reports.cost_grid(rows, "month")["rows"][0][2] == "—"


def test_checked_records_and_photo(kitchen):
    import base64
    import io
    from PIL import Image
    from tongjianyun.tongjianyun_supervision import workforce as wf

    co, site = kitchen
    worker = "School-" + frappe.generate_hash(length=10)
    frappe.get_doc(
        dict(
            doctype="Employee",
            name=worker,
            employee_name="检查测试",
            status="Active",
            company=co,
            date_of_joining=today(),
        )
    ).db_insert()
    wf._store(
        wf.LINK,
        wf._key(co, site, worker),
        dict(company=co, canteen=site, employee=worker, disabled=0),
        "",
    )
    fields = {
        "人员": worker,
        "检查类型": "晨检",
        "体温℃": "36.5",
        "结果": "通过",
        "处理": "无",
    }
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), "green").save(buf, format="PNG")
    key = reg.save(
        co,
        site,
        "checks",
        today(),
        fields,
        image=base64.b64encode(buf.getvalue()).decode(),
    )
    assert reg.photo(co, site, "checks", key)
    assert frappe.db.count(wf.CHECK, dict(employee=worker, canteen=site)) == 1
    assert any(
        "通过" in str(row)
        for row in reports.read(co, site, "bureau_checks", today(), today())["rows"]
    )
    row = reg.read(*kitchen, "checks", today(), today())["rows"][0]
    fields.update({"结果": "异常", "不合格原因": "测试", "处理": "已安排复核"})
    reg.save(co, site, "checks", today(), fields, key, row["version"])
    assert (
        frappe.db.count(wf.CHECK, dict(employee=worker, canteen=site, outcome="异常"))
        == 1
    )
    with pytest.raises(frappe.PermissionError):
        reg.photo(co, site, "exam", key)
    with pytest.raises(frappe.ValidationError):
        reg.save(co, site, "checks", today(), fields)


def test_loss_review(kitchen, monkeypatch):
    co, site = kitchen
    fields = {"食材": "I", "库房": "W", "损耗量": "1", "单位": "kg", "原因": "破损"}
    monkeypatch.setattr(reg, "validate", lambda *args: fields)
    key = reg.save(*kitchen, "loss", today(), fields)

    def transition(action):
        reg.change(
            *kitchen, "loss", key, str(frappe.get_doc(a.ENTRY, key).modified), action
        )

    transition("提交")
    with pytest.raises(frappe.PermissionError):
        transition("审核通过")
    frappe.set_user(_account(co, r.DIRECTOR))
    transition("审核通过")
    assert frappe.get_doc(a.ENTRY, key).state == "已审核"
    with pytest.raises(frappe.ValidationError):
        transition("删除草稿")


def test_inventory_views(kitchen, monkeypatch):
    from tongjianyun.tests.test_regional_inventory import sample, school

    co, site = kitchen
    rows = sample(school(co))
    for row in rows:
        row["site"] = site
    monkeypatch.setattr(
        reports.stock.source,
        "warehouses",
        lambda s: ({"W": {"site": site}, "X": {"site": "other"}}, []),
    )

    def load(s, stores, *dates):
        assert list(stores) == ["W"]
        return rows

    monkeypatch.setattr(reports.stock, "load", load)
    for v in reports.INV:
        result = reports.read(co, site, v, today(), today())
        assert result["headers"] and result["rows"]
        assert all(len(row) == len(result["headers"]) for row in result["rows"])


def test_guide_rechecks_and_creates_only_drafts(kitchen, monkeypatch):
    co, site = kitchen
    week = frappe._dict(name="W", material_request=None, docstatus=1)
    monkeypatch.setattr(a, "scoped_week", lambda *args: week)
    monkeypatch.setattr(
        api.meal_procurement,
        "create_material_request",
        lambda w: dict(material_request="R", created=True),
    )
    assert api.procure(co, site, "W")["doctype"] == "Material Request"
    week.material_request = "R"
    with pytest.raises(frappe.ValidationError):
        api.procure(co, site, "W")
    monkeypatch.setattr(api, "stage", lambda *args: dict(quotes=[dict(name="Q")]))
    with pytest.raises(frappe.ValidationError):
        api.procure(co, site, "W", "R", "Foreign")

    def make(request, quote, arrival_date):
        assert request == "R" and quote == "Q" and arrival_date == today()
        return dict(purchase_order="PO", created=True)

    monkeypatch.setattr(api.request_progress, "make_order", make)
    assert api.procure(co, site, "W", "R", "Q", today()) == dict(
        doctype="Purchase Order", name="PO", created=True
    )
    with pytest.raises(frappe.PermissionError):
        api.history(co, site, "W", "R", "Q", "another-school")
    monkeypatch.setattr(
        api,
        "_copy_lines",
        lambda *args: (
            "supplier",
            [dict(source_row="L", schedule_date=today(), qty=2)],
        ),
    )
    with pytest.raises(frappe.ValidationError):
        api.procure(co, site, "W", "R", "Q", today(), "prior", "[]")


def test_menu_policy_and_roles(kitchen, monkeypatch):
    co, site = kitchen
    u = _account(co, r.SAFETY)
    frappe.set_user(u)
    model = api.dashboard(co, site)
    assert not model["accounts"] and "checks" in model["registers"]
    assert "进销存" not in model["reports"]
    denied = {"Page:school-ledgers": {co}}
    monkeypatch.setattr(a.menu_access, "restrictions", lambda *args: (denied, {co}))
    with pytest.raises(frappe.PermissionError):
        reg.read(co, site, "checks", today(), today())
    with pytest.raises(frappe.PermissionError):
        reports.read(co, site, "samples", today(), today())
    denied["Page:school-center"] = {co}
    with pytest.raises(frappe.PermissionError):
        api.dashboard(co, site)


def test_draft_authorization_and_units(kitchen, monkeypatch):
    co, site = kitchen
    data = {
        "食材": "grain",
        "库房": "native",
        "单位": "kg",
        "用途": "备餐",
        "申请量": "1.2",
    }
    monkeypatch.setattr(reg, "validate", lambda *args: data)
    doc = reg.save(*kitchen, "issue", today(), data)
    with pytest.raises(frappe.ValidationError):
        reg.stock_draft(
            *kitchen, "issue", doc, str(frappe.get_doc(a.ENTRY, doc).modified)
        )
    with pytest.raises(frappe.PermissionError):
        reg.stock_draft(*kitchen, "test", doc, "")
    frappe.set_user(_account(co, r.KITCHEN))
    with pytest.raises(frappe.PermissionError):
        reg.stock_draft(*kitchen, "issue", doc, "")


def test_site_page_and_cost(kitchen):
    page = frappe.get_doc("Page", "school-center")
    page.load_assets()
    assert page.is_permitted() and "学校管理中心" in page.script
    assert len(frappe.get_doc("Sidebar", "学校管理中心").items) == len(a.AREAS)
    meal = dict(
        slot="午餐", people=0, amount=12, basis="审核快照", missing=0, invalid=False
    )
    days = [dict(day=today(), week="W", meals=[meal])]
    assert reports.cost_grid(days, "meal")["rows"][0][4:6] == ["12.00", "—"]
    meal.update(people=20, missing=1)
    assert reports.cost_grid(days, "meal")["rows"][0][4:6] == ["—", "—"]
