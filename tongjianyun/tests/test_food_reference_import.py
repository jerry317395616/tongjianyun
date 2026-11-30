"""Pack regressions plus integration checks run by scripts/check-site.sh on a disposable site."""

import json
from decimal import Decimal
from importlib.resources import files


# Independent spot-checks from USDA FoodData Central SR Legacy, per 100 g edible portion.
ENERGY_AND_PROTEIN = {
    "169756": (365, "7.13"),   # Raw unenriched long-grain white rice
    "170393": (41, "0.93"),    # Raw carrot
    "171077": (120, "22.5"),   # Raw boneless skinless chicken breast
    "171287": (143, "12.56"),  # Raw whole egg
    "172217": (61, "3.15"),    # Whole milk, 3.25% fat, no added vitamins A/D
}


def _pack():
    resource = files("tongjianyun").joinpath("data", "ingredient_nutrition_pilot.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def test_pilot_includes_each_food_group_and_unambiguous_source_ids():
    from tongjianyun.food_group_catalog import FOOD_GROUPS

    foods = _pack()["foods"]
    assert {"谷类及制品", "蔬菜类及制品", "禽肉类及制品",
            "蛋类及制品", "乳类及制品"} <= {food["category"] for food in foods}
    assert len({food["id"] for food in foods}) == len(foods)
    for food in foods:
        assert food["subcategory"] in FOOD_GROUPS[food["category"]]
        assert food["source_url"].startswith("https://") and food["id"] in food["source_url"]
    by_id = {food["id"]: food["nutrients"] for food in foods}
    for source_id, (kcal, protein) in ENERGY_AND_PROTEIN.items():
        assert Decimal(str(by_id[source_id]["energy"])) == Decimal(kcal)
        assert Decimal(str(by_id[source_id]["protein"])) == Decimal(protein)


def installed_profiles():
    """Read actual installed Items and submitted profiles before and after migration."""
    import frappe

    from tongjianyun.food_nutrition import MATCHED, PROFILE, STATUS, approved_profiles, nutrient_values
    from tongjianyun.ingredient_library import MARKER
    from tongjianyun.recipe_nutrition import _calculate
    from tongjianyun.standard_recipes import NET_QTY

    pack = _pack()
    identities = {}
    for food in pack["foods"]:
        reference = "usda-fdc:" + food["id"]
        records = frappe.get_all("Item", filters={"custom_tjy_food_reference": reference},
                                 fields=["name", "item_group", MARKER, STATUS])
        assert len(records) == 1, (reference, records)
        item = records[0]
        assert item.get(MARKER) and item.get(STATUS) == MATCHED
        assert item.item_group == food["subcategory"]
        profile = approved_profiles([item.name])[item.name]
        assert frappe.db.count(PROFILE, {"item_code": item.name}) == 1
        assert food["source_url"] in profile.source_reference
        version, raw = frappe.db.get_value(PROFILE, profile.name, ["reference_version", "source_nutrients"])
        assert version == pack["version"] and json.loads(raw) == food["source_nutrients"]
        assert nutrient_values(profile) == {
            key: Decimal(str(value)) for key, value in food["nutrients"].items() if value is not None
        }, reference
        identities[food["id"]] = [item.name, profile.name]

    # USDA SR Legacy raw carrot, 41 kcal and 0.93 g protein per 100 g.
    # Gross weight is 0.100 kg, edible weight 0.080 kg, divided between two servings.
    carrot, carrot_profile = identities["170393"]
    row = frappe._dict(item_code=carrot, uom="kg", qty="0.100", serving=Decimal(2), **{NET_QTY: "0.080"})
    line = _calculate({"fixture": [row]})["fixture"][0]
    assert line["profile"] == carrot_profile and Decimal(line["grams"]) == 40
    assert Decimal(line["amounts"]["energy"]) == Decimal("16.4")
    assert Decimal(line["amounts"]["protein"]) == Decimal("0.372")
    assert Decimal(line["amounts"]["vitamin_a"]) == 334  # 835 µg RAE per 100 g
    assert Decimal(line["amounts"]["cholesterol"]) == 0
    assert "vitamin_e" not in line["amounts"]  # Alpha-tocopherol alone does not give total vitamin E.
    return identities


def verify_upgrade_conflicts():
    """Exercise native documents inside a rolled-back transaction on the CI site."""
    import frappe

    from tongjianyun.demo import _require_demo
    from tongjianyun.food_nutrition import PROFILE, approved_profiles
    from tongjianyun.food_reference_import import _import_pack

    _require_demo()
    pack = _pack()
    food = pack["foods"][0]
    ref = "usda-fdc:" + food["id"]
    code = frappe.db.get_value("Item", {"custom_tjy_food_reference": ref}, "name")
    assert code
    newer = dict(pack, version=pack["version"] + "-test", foods=[food])
    frappe.db.savepoint("nutrition_release_test")
    try:
        local = frappe.get_doc({"doctype": PROFILE, "item_code": code, "protein": "2.75",
                                "source_reference": "本园送检样本"}).insert()
        for state in ("draft", "submitted"):
            if state == "submitted":
                local.submit()
            result = _import_pack(newer)
            assert result["created_profiles"] == 0
            assert ref in [row["reference"] for row in result["review"]], state
        assert approved_profiles([code])[code].name == local.name
    finally:
        frappe.db.rollback(save_point="nutrition_release_test")

    frappe.db.savepoint("nutrition_update_test")
    try:
        previous = approved_profiles([code])[code].name
        change = _import_pack(newer)
        assert change["created_items"] == 0 and change["created_profiles"] == 1
        assert frappe.db.get_value(PROFILE, previous, "docstatus") == 1
        assert approved_profiles([code])[code].name != previous
        assert _import_pack(newer)["created_profiles"] == 0
    finally:
        frappe.db.rollback(save_point="nutrition_update_test")

    # Simulate a new source entry that shares its Chinese name with an existing Item.
    other_id = "999999999"
    another = dict(food, id=other_id, source_url=food["source_url"].replace(food["id"], other_id))
    assert not frappe.db.exists("Item", {"custom_tjy_food_reference": "usda-fdc:" + other_id})
    frappe.db.savepoint("nutrition_name_test")
    try:
        conflict = _import_pack(dict(newer, foods=[another]))
        assert conflict["created_items"] == conflict["created_profiles"] == 0
        assert "usda-fdc:" + other_id in [row["reference"] for row in conflict["review"]]
        assert frappe.db.get_value("Item", code, "custom_tjy_food_reference") == ref
    finally:
        frappe.db.rollback(save_point="nutrition_name_test")
