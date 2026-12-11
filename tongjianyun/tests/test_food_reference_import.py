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


def test_supplement_preserves_originals_and_labels_every_estimate():
    import gzip

    from tongjianyun.food_composition_supplement import complete_catalog, estimated_fields
    from tongjianyun.nutrition_math import NUTRIENTS

    data = files("tongjianyun").joinpath("data", "nlc_food_catalog.json.gz")
    pack = json.loads(gzip.decompress(data.read_bytes()))
    originals = {food["id"]: dict(food["nutrients"]) for food in pack["foods"]}
    filled = complete_catalog(pack, NUTRIENTS)
    for food in filled["foods"]:
        values = food["nutrients"]
        original = originals[food["id"]]
        assert values.keys() == NUTRIENTS.keys()
        assert all(values[key] == value for key, value in original.items())
        estimates = estimated_fields({**values, "source_nutrients": food["source_nutrients"]})
        assert estimates.keys() == values.keys() - original.keys()
        assert all(row["url"].endswith(f"/{row['fdc_id']}/nutrients") for row in estimates.values())
    by_id = {food["id"]: food for food in filled["foods"]}
    assert Decimal(by_id["380"]["nutrients"]["vitamin_a"]) == 835  # USDA raw carrot, μg RAE
    assert Decimal(by_id["1500"]["nutrients"]["protein"]) == 0  # USDA peanut oil, g
    profile = dict(by_id["380"]["nutrients"], source_nutrients=by_id["380"]["source_nutrients"])
    profile["vitamin_a"] = "123"
    assert "vitamin_a" not in estimated_fields(profile)


def installed_profiles():
    """Check all NLC identities and a recipe on the freshly installed disposable site."""
    import hashlib

    import frappe

    from tongjianyun.food_nutrition import MATCHED, PROFILE, STATUS, approved_profiles, nutrient_values
    from tongjianyun.food_reference_import import REFERENCE_FIELD
    from tongjianyun.ingredient_library import MARKER
    from tongjianyun.nlc_food_catalog import load_catalog
    from tongjianyun.recipe_nutrition import _calculate
    from tongjianyun.standard_recipes import NET_QTY

    pack = load_catalog()
    records = frappe.get_all(
        "Item", filters={REFERENCE_FIELD: ["like", "nlc:%"]},
        fields=["name", "item_name", "item_group", "image", MARKER, STATUS, REFERENCE_FIELD],
    )
    items = {item.get(REFERENCE_FIELD): item for item in records}
    assert len(items) == len(records) == len(pack["foods"]) == 1356
    codes = [item.name for item in records]
    profiles = approved_profiles(codes)
    assert len(profiles) == frappe.db.count(PROFILE, {"item_code": ["in", codes]}) == len(items)
    identities = []
    for food in pack["foods"]:
        item = items[f"nlc:{food['id']}"]
        assert item.item_name == food["name"] and item.get(MARKER) and item.get(STATUS) == MATCHED
        assert item.image == food["image"], item.name
        profile = profiles[item.name]
        assert food["source_url"] in profile.source_reference
        assert nutrient_values(profile) == {
            key: Decimal(str(value)) for key, value in food["nutrients"].items() if value is not None
        }, food["id"]
        identities.append((item.name, item.image, profile.name))

    # Two entries called 煎饼 have different source numbers. Both belong in the library.
    assert items["nlc:1202"].item_name == items["nlc:1222"].item_name
    assert items["nlc:1202"].name != items["nlc:1222"].name
    for source_id in ("1571", "1613"):
        assert items[f"nlc:{source_id}"].item_group == "未分亚类（官网其它）"

    # NLC millet has 9 g protein per 100 g edible. Two servings share 80 g net.
    millet = items["nlc:301"]
    row = frappe._dict(item_code=millet.name, uom="kg", qty="0.100", serving=Decimal(2), **{NET_QTY: "0.080"})
    line = _calculate({"fixture": [row]})["fixture"][0]
    assert line["profile"] == profiles[millet.name].name and Decimal(line["grams"]) == 40
    assert Decimal(line["amounts"]["protein"]) == Decimal("3.6")
    assert "vitamin_a" in line["amounts"] and "vitamin_a" in line["estimated"]
    assert "protein" not in line["estimated"]
    return hashlib.sha256(json.dumps(sorted(identities)).encode()).hexdigest()


def verify_upgrade_conflicts():
    """Exercise native documents inside a rolled-back transaction on the CI site."""
    import frappe

    from tongjianyun.demo import _require_demo
    from tongjianyun.food_nutrition import PROFILE, approved_profiles
    from tongjianyun.food_reference_import import _import_pack, install_usda_pilot

    _require_demo()
    # The legacy pilot is now opt-in. Exercise its pre-existing upgrade contract.
    install_usda_pilot()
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
