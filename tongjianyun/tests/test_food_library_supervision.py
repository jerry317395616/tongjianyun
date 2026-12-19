"""Cross-school enforcement and end-to-end application tests on disposable Frappe sites."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
import pytest

from tongjianyun import food_nutrition, ingredient_library as library
from tongjianyun.tongjianyun_supervision import (
    food_scope as scope,
    food_library as api,
    food_proposals as forms,
    directory,
    regional_pricing,
)

D = frappe._dict
VALUES = dict(energy="120", protein="3.2", fat="1", carbohydrate="20")


def test_implicit_and_restricted_defaults():
    rows = [
        D(company="", item_code="N", use_state="指定学校"),
        D(company="A", item_code="N", use_state="启用"),
        D(company="A", item_code="G", use_state="停用"),
        D(company="B", item_code="N", use_state="继承"),
    ]
    assert scope.blocked_by([], ["A"]) == {"A": set()}
    assert scope.blocked_by(rows, ["A", "B"]) == {"A": {"G"}, "B": {"N"}}
    assert not api.visible(rows[0], None, False)
    assert api.visible(rows[0], rows[1], False)
    assert api.visible(rows[0], None, True)


def test_new_permissions_never_inherit_from_pricing():
    grant = D(
        assigned_role="监管检查员",
        jurisdiction="",
        actions="read,pricing,food_review,food_edit",
    )
    assert "foods" not in directory._rights(grant.assigned_role, grant, None)
    grant.actions += "," + "foods,food_assign,food_nutrition"
    rights = directory._rights(grant.assigned_role, grant, None)
    assert "foods" in rights and not any(k.startswith("food_") for k in rights)
    with pytest.raises(frappe.PermissionError):
        scope.eligible({"A": dict(rights=rights)}, "B")


def test_nested_dishes_and_cancelled_purchases():
    rows = {
        "R": [D(parent="R", item_code="prepared", bom_no="N")],
        "N": [
            D(parent="N", item_code="food"),
            D(parent="N", item_code="loop", bom_no="R"),
        ],
    }

    def children(_, filters, fields):
        return [r for k in filters["parent"][1] for r in rows.get(k, [])]

    with (
        patch.object(scope, "blocked", return_value={"food"}),
        patch.object(scope.board, "_rows", side_effect=children),
    ):
        assert scope.restricted_recipes("A", {"R", "Z"}) == {"R": {"food"}}
    with patch.object(scope, "require_available") as check:
        for k in ("Purchase Order", "Material Request"):
            test = SimpleNamespace(
                company="A",
                doctype=k,
                material_request_type="Purchase",
                items=[D(item_code="i")],
                docstatus=0,
            )
            scope.procurement(test)
            test.docstatus = 2
            scope.procurement(test)
        assert check.call_count == 2


def test_food_data_and_estimates():
    assert forms._values(VALUES | dict(calcium="0"))["calcium"] == "0"
    assert "zinc" not in forms._values(VALUES)
    for values in (
        dict(energy="100"),
        VALUES | dict(fat="-1"),
        VALUES | dict(fat="NaN"),
        VALUES | dict(protein="120"),
    ):
        with pytest.raises(frappe.ValidationError):
            forms._values(values)
    with pytest.raises(frappe.ValidationError):
        forms._values(VALUES, D(iron="1"))
    with pytest.raises(frappe.ValidationError):
        api.details(dict(shelf_days="-3"))
    with pytest.raises(frappe.ValidationError):
        forms._composition(dict(values=VALUES))
    with patch.object(
        api.board,
        "_rows",
        return_value=[D(name="F", item_name="杏", **{library.ALIASES: "杏子\nＡＢＣ"})],
    ):
        with pytest.raises(frappe.ValidationError):
            forms.check_unique(" abc ")


def test_independent_approval():
    r = D(stage=forms.PENDING, submitted_by=frappe.session.user)
    assert forms._actions(r, ["food_review"], True, False) == ["撤回"]
    r.submitted_by = "another"
    assert not forms._actions(r, ["food_review"], False, True)
    assert "审核通过" in forms._actions(r, ["food_review"], False, False)
    r.stage = forms.READY
    r.reviewer = "reviewer"
    assert not forms._actions(r, ["food_review"], False, False)
    assert "确认入库" in forms._actions(r, [], True, False)


@pytest.fixture
def schools():
    frappe.db.savepoint("tjy_food_schools")
    try:
        ids = ["School-" + frappe.generate_hash(length=10) for _ in range(2)]
        rights = ["foods", "food_nutrition", "food_assign", "food_edit", "food_review"]
        schools = {
            co: dict(id=co, title=co, area="", areas=[], rights=rights) for co in ids
        }
        with patch.object(scope, "scope", return_value=(schools, True)):
            yield ids
    finally:
        frappe.db.rollback(save_point="tjy_food_schools")


def test_native_library_and_assignment_round_trip(schools):
    a, b = schools
    data = api.dashboard(a)
    assert data["groups"] and data["foods"] and data["units"]
    f = next(i for i in data["foods"] if i["enabled"] and i["origin"] == "内置标准")
    code = f["code"]
    sample = api.nutrition(a, code)
    assert sample["profile"] and sample["source"]
    api.portal(a, 1)
    assert api._portal(a)["enabled"]
    spec = dict(company=a, code=code, details={"spec": "示例规格", "storage": "示例"})
    api.save_food(spec)
    with pytest.raises(frappe.ValidationError):
        api.save_food(spec)
    assert api._item(code, a, False)["details"]["spec"] == "示例规格"
    assert api._item(code, b, False)["details"].get("spec") != "示例规格"
    parent = next(r["parent"] for r in data["groups"] if r["id"] == f["group"])
    folder = dict(company=a, title="区域分类测试", parent=parent)
    with pytest.raises(frappe.PermissionError):
        api.save_folder(dict(folder, additional=["unauthorized"]))
    key = api.save_folder(dict(folder, additional=[b]))
    assert (
        api.folders(b)[0]["id"] != key and api.folders(b)[0]["title"] == folder["title"]
    )
    batch = dict(companies=[a], codes=[code], action="分类", folder=key)
    api.batch(batch, api.batch(batch)["token"])
    with pytest.raises(frappe.ValidationError):
        api.save_folder(
            dict(folder, id=key, version=api.folders(a)[0]["version"], remove=True)
        )
    with pytest.raises(frappe.ValidationError):
        api.batch(dict(batch, companies=[b]))
    with pytest.raises(frappe.PermissionError):
        api.batch(dict(batch, companies=["unauthorized"]))
    batch = dict(companies=[a], codes=[code], action="停用")
    preview = api.batch(batch)
    assert preview["count"] == 1
    api.batch(batch, preview["token"])
    assert code in scope.blocked(a) and code not in scope.blocked(b)
    for dt in ("Material Request", "Purchase Order"):
        doc = SimpleNamespace(
            company=a,
            doctype=dt,
            material_request_type="Purchase",
            items=[D(item_code=code)],
            docstatus=1,
        )
        with pytest.raises(frappe.ValidationError):
            scope.procurement(doc)
        doc.company = b
        scope.procurement(doc)
    assert not any(
        row["code"] == code for row in regional_pricing.available_catalog([a])
    )
    with pytest.raises(frappe.ValidationError):
        api.batch(batch, preview["token"])
    batch.update(action="继承")
    api.batch(batch, api.batch(batch)["token"])
    assert code not in scope.blocked(a)


def test_native_proposal_publishes_only_to_applicant_and_versions_nutrients(schools):
    a, b = schools
    meta = api.dashboard(a)
    payload = dict(
        company=a,
        operation=forms.NEW,
        title="测试食材" + frappe.generate_hash(length=8),
        group=meta["groups"][0]["id"],
        unit=meta["units"][0],
        reason="回归校验",
        details={"spec": "示例规格"},
    )
    name = forms.request(payload)
    with pytest.raises(frappe.ValidationError):
        forms.request(payload)

    def decision(action):
        return dict(
            company=a,
            id=name,
            action=action,
            version=str(frappe.db.get_value(scope.REQUEST, name, "modified")),
            values=VALUES,
            source="测试站点模拟成分数据",
        )

    with pytest.raises(frappe.PermissionError):
        forms.decide(decision("审核通过"))
    with pytest.raises(frappe.PermissionError):
        forms.decide(dict(decision("审核通过"), company=b))
    # Simulate another applicant for independent review on the temporary site.
    frappe.db.set_value(
        scope.REQUEST, name, "submitted_by", "applicant@example.invalid"
    )
    assert forms.decide(decision("审核通过")) == forms.READY
    assert forms.decide(decision("确认入库")) == forms.DONE
    code = frappe.db.get_value(scope.REQUEST, name, "item_code")
    assert code not in scope.blocked(a) and code in scope.blocked(b)
    assert api._item(code, a, False)["details"]["spec"] == "示例规格"
    with pytest.raises(frappe.PermissionError):
        api._item(code, b, False)
    old = api.nutrition(a, code)
    assert old["values"]["protein"] == "3.2"
    data = dict(
        company=a,
        code=code,
        operation=forms.UPDATE,
        reason="修订模拟数据",
        previous=old["profile"],
        values=VALUES | dict(protein="3.5"),
        source="示例版本2",
    )
    name = forms.request(data)
    frappe.db.set_value(
        scope.REQUEST, name, "submitted_by", "applicant@example.invalid"
    )
    forms.decide(decision("审核通过"))
    forms.decide(decision("确认入库"))
    latest = api.nutrition(a, code)
    assert latest["profile"] != old["profile"] and latest["values"]["protein"] == "3.5"
    assert (
        frappe.db.get_value(food_nutrition.PROFILE, old["profile"], "protein") == "3.2"
    )
