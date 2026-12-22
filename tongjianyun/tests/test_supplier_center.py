"""Integration tests. All records belong to the rolled-back kitchen fixture."""

import frappe
import pytest
from frappe.utils import add_days, today

from tongjianyun import meal_supplier_portal as portal
from tongjianyun.canteen_ops import common as c
from tongjianyun.tests.test_cockpit import kitchen as kitchen
from tongjianyun.tests.test_family_center import picture, seed
from tongjianyun.tests.test_regional_complaints import _account
from tongjianyun.tongjianyun_supplier import access as a
from tongjianyun.tongjianyun_supplier import api


def linked_user(co, v):
    user = _account(co, a.r.SUPPLIER)
    frappe.db.set_value("User", user, "user_type", "Website User")
    seed(
        "Portal User",
        parent=v,
        parenttype="Supplier",
        parentfield="portal_users",
        user=user,
    )
    seed(
        "User Permission",
        user=user,
        allow="Supplier",
        for_value=v,
        apply_to_all_doctypes=1,
    )
    frappe.clear_cache(user=user)
    return user


def child(dt, key, **fields):
    return seed(
        frappe.get_meta(dt).get_field("items").options,
        parent=key,
        parentfield="items",
        parenttype=dt,
        **fields,
    )


@pytest.fixture
def vendor(kitchen):
    co, s = kitchen
    v = seed("Supplier", supplier_name="测试供货", disabled=0)
    uid = linked_user(co, v)
    code = seed("Item", item_name="米", stock_uom="Kg", disabled=0, is_stock_item=1)
    req = seed("Material Request", company=co, docstatus=1)
    seed(c.DISPATCH, company=co, canteen=s, material_request=req, docstatus=1)
    po = seed(
        a.PO,
        company=co,
        supplier=v,
        transaction_date=today(),
        schedule_date=today(),
        currency="CNY",
        grand_total=12,
        docstatus=1,
        status="To Receive and Bill",
    )
    for i in (1, 2):
        child(
            a.PO,
            po,
            item_code=code,
            item_name="米",
            qty=2,
            uom="Kg",
            rate=3,
            amount=6,
            material_request=req,
            schedule_date=add_days(today(), i),
            docstatus=1,
            idx=i,
        )
    frappe.set_user(uid)
    return v, po, code


def test_supplier_accept(kitchen, vendor):
    v, po, code = vendor
    assert portal.website_home(frappe.session.user) == portal.ROOT
    assert api.overview(v)["orders"][0]["canAccept"]
    doc = api.details(v, [po])[0]
    select = dict(op="accept", selection=[dict(id=po, version=doc["version"])])
    api.act(v, select)
    view = api.overview(v)
    assert len(view["deliveries"]) == 2
    assert all(x["stage"] == "已接单" for x in view["deliveries"])
    with pytest.raises(frappe.ValidationError):
        api.act(v, select)
    assert not api.lots(v)
    for batch in view["deliveries"]:
        row = frappe.get_doc(c.DELIVERY, batch["id"]).items[0]
        frappe.db.set_value(
            row.doctype,
            row.name,
            dict(
                lot_number="L1",
                manufactured_on=today(),
                expires_on=add_days(today(), 10),
            ),
        )
    parts = [dict(**x) for x in api.lots(v)]
    assert len(parts) == 2
    data = dict(op="pack", lot="L1", package="包1", qty=3, parts=parts)
    with pytest.raises(frappe.ValidationError):
        api.act(v, data)
    data["parts"] = [dict(parts[0], qty=1), dict(parts[0], qty=1), parts[1]]
    data.update(qty=4)
    api.act(v, data)
    data.update(package="包2")
    with pytest.raises(frappe.ValidationError):
        api.act(v, data)
    label = api.overview(v)["records"][0]
    assert len(label["fields"]["parts"]) == 3
    assert not api.lots(v)
    api.act(v, dict(op="void", id=label["id"], version=label["version"], reason="调整"))


def test_supplier_change(kitchen, vendor):
    co, s = kitchen
    v, po, code = vendor
    doc = api.details(v, [po])[0]
    key = api.act(
        v,
        dict(
            op="case",
            order=po,
            kind="change",
            line=doc["lines"][0]["id"],
            version=doc["version"],
            reason="调价",
            rate=4,
        ),
    )["id"]
    with pytest.raises(frappe.ValidationError):
        api.act(v, dict(op="accept", selection=[doc]))
    assert not api.overview(v)["orders"][0]["canAccept"]
    assert api.details(v, [po])[0]["lines"][0]["rate"] == 3
    with pytest.raises(frappe.PermissionError):
        api.school_board(co, s)
    frappe.set_user("Administrator")
    assert s in api.options()[co]
    row = api.school_board(co, s)["rows"][0]
    assert row["id"] == key and "同意换单" in row["actions"]
    api.handle(
        co,
        s,
        dict(vendor=v, id=key, version=row["version"], note="核价", op="同意换单"),
    )
    assert frappe.db.get_value(a.DT, key, "stage") == "待换单"


def test_supplier_posts(kitchen, vendor):
    co, s = kitchen
    v, po, code = vendor
    uid = frappe.session.user
    with pytest.raises(frappe.PermissionError):
        api.overview("other")
    with pytest.raises(frappe.PermissionError):
        api.act(v, dict(op="assign", user=uid, job="供应商管理员"))
    frappe.set_user("Administrator")
    api.handle(co, s, dict(op="assign", vendor=v, user=uid, job="配送员", was=a.LEGACY))
    frappe.set_user(uid)
    assert set(api.overview(v)["rights"]) == {"orders", "ship"}
    assert "rate" not in api.details(v, [po])[0]["lines"][0]
    with pytest.raises(frappe.PermissionError):
        api.act(v, dict(op="accept", selection=[]))
    with pytest.raises(frappe.PermissionError):
        api.catalog(v)
    with pytest.raises(frappe.PermissionError):
        api.act(v, dict(op="profile", kind="company"))
    frappe.set_user("Guest")
    with pytest.raises(frappe.PermissionError):
        api.overview(v)


def test_supplier_billing(kitchen, vendor):
    co, s = kitchen
    v, po, code = vendor
    shared = dict(company=co, supplier=v, docstatus=1)
    pr = seed(a.PR, posting_date=today(), currency="CNY", **shared)
    child(
        a.PR,
        pr,
        item_code=code,
        uom="Kg",
        qty=4,
        net_rate=3,
        net_amount=12,
        purchase_order=po,
    )
    back = seed(
        a.PR,
        posting_date=today(),
        currency="CNY",
        return_against=pr,
        is_return=1,
        **shared,
    )
    child(
        a.PR,
        back,
        item_code=code,
        uom="Kg",
        qty=-1,
        net_rate=3,
        net_amount=-3,
        purchase_order=po,
    )
    seed(c.RECEIVING, canteen=s, purchase_receipt=pr, arrived_at=today(), **shared)
    st = seed(
        c.STATEMENT,
        canteen=s,
        net_total=9,
        currency="CNY",
        from_date=today(),
        to_date=today(),
        **shared,
    )
    child(
        c.STATEMENT,
        st,
        purchase_receipt=pr,
        item_code=code,
        net_value=9,
        unit_rate=3,
        quantity=3,
    )
    view = api.overview(v)
    assert sum(x["amount"] for x in view["ledger"]) == 9
    row = view["statements"][0]
    data = dict(
        op="upload",
        id=st,
        version=row["version"],
        receipt=pr,
        number="T-123",
        issued=today(),
        net=6,
        gross=9,
        file=picture(),
        ext="png",
    )
    with pytest.raises(frappe.ValidationError):
        api.act(v, data)
    data.update(net=9)
    key = api.act(v, data)["id"]
    with pytest.raises(frappe.ValidationError):
        api.act(v, data)
    assert api.act(v, dict(op="file", id=key))["content"] == data["file"]
    frappe.set_user("Administrator")
    rec = api.school_board(co, s)["rows"][0]
    assert rec["proof"] and "_file" not in rec["fields"]
    api.handle(
        co,
        s,
        dict(op="审核通过", vendor=v, id=key, version=rec["version"], note="符合"),
    )
    assert frappe.db.get_value(a.DT, key, "stage") == "已核验"


def test_supplier_portal_and_products(kitchen, vendor, monkeypatch):
    from tongjianyun.ingredient_library import MARKER
    from tongjianyun.www import meal_supplier

    co, site = kitchen
    v, po, code = vendor
    monkeypatch.setattr(
        frappe.local, "form_dict", frappe._dict(tab="orders", supplier=v), raising=False
    )
    context = frappe._dict()
    meal_supplier.get_context(context)
    assert context.model["hub"] == "orders" and "dashboard" not in context.model
    assert "quote" in context.model["rights"]
    frappe.db.set_value("Item", code, MARKER, 1)
    assert code in api.catalog(v)
    fields = dict(商品名称="粳米", 品牌="样例", 规格="5kg", 包装单位="袋", 产地="陕西")
    product = dict(op="profile", kind="product", code=code, fields=fields)
    key = api.act(v, frappe.as_json(product))["id"]
    row = next(r for r in api.overview(v)["records"] if r["id"] == key)
    fields["规格"] = "10kg"
    update = dict(product, id=key, version=row["version"])
    api.act(v, update)
    with pytest.raises(frappe.ValidationError):
        api.act(v, update)
    assert frappe.db.get_value("Item", code, "item_name") == "米"
    assert api.overview(v)["records"][0]["fields"]["规格"] == "10kg"
    assert portal._address(v, tab="delivery") in context.model["urls"].values()


def test_supplier_school_isolation(kitchen, vendor):
    co, site = kitchen
    v, po, code = vendor
    order = api.details(v, [po])[0]
    other = seed("Company", is_group=0, default_currency="CNY")
    frappe.db.set_value(a.PO, po, "company", other)
    assert not api.overview(v)["orders"]
    with pytest.raises(frappe.PermissionError):
        api.details(v, [po])
    with pytest.raises(frappe.PermissionError):
        api.act(v, dict(op="accept", selection=[order]))
    assert not frappe.db.exists(c.DELIVERY, dict(purchase_order=po))


def test_supplier_issued_history(vendor):
    v, po, _ = vendor
    original = api.details(v, [po])[0]
    api.act(v, dict(op="accept", selection=[original]))
    batch = api.overview(v)["deliveries"][0]
    assert portal.delivery_detail(v, batch["id"])["writable"]
    frappe.db.set_value(a.PO, po, "docstatus", 2)
    assert not portal.delivery_detail(v, batch["id"])["writable"]
    row = api.overview(v)["orders"][0]
    assert row["stage"] == "已取消" and not row["canAccept"]
    doc = api.details(v, [po])[0]
    with pytest.raises(frappe.ValidationError):
        api.act(v, dict(op="accept", selection=[doc]))
    frappe.db.set_value(a.PO, po, "docstatus", 0)
    assert not api.overview(v)["orders"]
    with pytest.raises(frappe.PermissionError):
        api.details(v, [po])
