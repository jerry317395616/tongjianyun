"""Offline proofs for menu preview, nutrition coverage, stock consumption and locking."""
from datetime import date
from decimal import Decimal as D
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tongjianyun import menu_recommendation_engine as engine
from tongjianyun.menu_optimization import Evidence, _lots, _prices, preferences

MON, TUE = "2026-12-14", "2026-12-15"


def dish(name):
    return dict(item=name, bom="配方"+name, label=name, protein="", category="主食", parts={"主食"}, slots=["午餐"])


RICE, PUMPKIN, BUN = map(dish, ("米饭", "南瓜粥", "馒头"))
POOL = [RICE, PUMPKIN, BUN]


def evidence(**prefs):
    items = {"米": SimpleNamespace(item_name="大米"), "瓜": SimpleNamespace(item_name="南瓜")}
    return Evidence(preferences(prefs), {}, {"南瓜粥"},
                    {"配方米饭": {"米": D(1)}, "配方南瓜粥": {"瓜": D("0.5")}}, items,
                    {(day, code): D(rate) for day in (MON, TUE) for code, rate in (("米", "1"), ("瓜", "8"))},
                    "CNY", {"瓜": [(MON, True, D("1")), (TUE, False, D("0.5"))]},
                    {day+"|午餐": 2 for day in (MON, TUE)}, set())


def lunches(proof, count=1, overrides=None, pool=None, eligible=None):
    rule = engine.default_rule()
    rule["slots"] = ["午餐"]
    rule["shape"]["午餐"].update(主食=count, 荤菜=0, 素菜=0, 汤羹=0)
    cells = engine.arrange(rule, [MON, TUE], {MON, TUE}, {}, pool or POOL, overrides,
                           optimize=proof, eligible=eligible)
    return [cell for cell in cells if cell["slot"] == "午餐"]


class TestMenuOptimization(TestCase):
    def test_supply_rotation_budget_and_allergy_restrictions(self):
        proof = evidence(local="南瓜", seasonal="萝卜，南瓜")
        self.assertEqual(lunches(proof)[0]["dishes"][0]["selected"]["item"], "米饭")
        proof.mode = "supply"
        first = lunches(proof)[0]["dishes"][0]["selected"]
        self.assertEqual(first["item"], "南瓜粥")
        self.assertIn("临期", first["reason"])
        self.assertIn("本地供应偏好", first["reason"])
        self.assertIn("应季偏好", first["reason"])
        self.assertEqual(lunches(proof, eligible=lambda day, d: d != PUMPKIN)[0]["dishes"][0]["selected"]["item"], "米饭")
        with self.assertRaises(ValueError):
            lunches(proof, overrides={MON+"|午餐|主食|0": PUMPKIN["bom"]}, eligible=lambda day, d: d != PUMPKIN)
        proof.options = preferences({"budget": "2.00"})
        self.assertEqual(lunches(proof)[0]["dishes"][0]["selected"]["item"], "米饭")

    def test_pin_later_serving_and_reroll_other_parts(self):
        proof = evidence()
        second = MON+"|午餐|主食|1"
        cells = lunches(proof, count=2, overrides={second: RICE["bom"]})
        self.assertEqual(cells[0]["dishes"][1]["selected"]["item"], "米饭")
        previous = {p["part"]: p["selected"]["bom"] for c in cells for p in c["dishes"]}
        skip = cells[0]["dishes"][0]["part"]
        proof.options["avoid"] = {skip: previous.pop(skip)}
        new = lunches(proof, count=2, overrides=previous)
        changed = {p["part"]: p["selected"]["bom"] for c in new for p in c["dishes"]}
        self.assertNotEqual(changed.pop(skip), proof.options["avoid"][skip])
        self.assertEqual(changed, previous)

    def test_valid_lots_only_once_per_week_with_partial_units_and_estimates(self):
        proof = evidence(budget="3.50")
        cells = lunches(proof, pool=[PUMPKIN])
        recipes = {"配方南瓜粥": [{"amounts":{"energy":"150", "protein":"0"}, "estimated":["protein"]}]}
        s = proof.summary(cells, recipes)
        self.assertEqual((s["meals"], s["over"], s["cost"], s["energy"], s["protein"]), (2, 2, 4, 150, 0))
        self.assertTrue(s["estimated"])
        self.assertEqual((s["overlap"], s["repeated"], s["shortage"]), (1, 1, 1))
        self.assertEqual(s["needed"], ["南瓜"])
        self.assertEqual(s["near"], ["南瓜"])
        self.assertEqual(proof.summary(cells, recipes), s)
        self.assertFalse(proof.basis(TUE, "配方南瓜粥")["near"])

    def test_existing_menu_counts_and_no_data_is_not_zero(self):
        proof = evidence(budget="1.00")
        proof.existing = {MON+"|早餐": [BUN]}
        proof.previous = proof.stock = None
        s = proof.summary(lunches(proof, pool=[RICE]), {"配方米饭":[{"amounts":{"protein":"1"}}]})
        self.assertEqual((s["meals"], s["repeats"]), (3, ["米饭"]))
        for field in ("protein", "energy", "cost", "over", "shortage", "overlap", "ingredients"):
            self.assertIsNone(s[field])
        proof.existing = None
        self.assertIsNone(proof.summary([], {}))

    def test_invalid_preferences_cannot_add_unreviewed_options(self):
        for bad in ({"budget":"NaN"}, {"budget":-1}, {"budget":"1.324"}, {"local":["api"]},
                    {"avoid":{MON:[]}}, {"bypass":True}, {"seasonal":"菜"*101}):
            with self.assertRaises(ValueError):
                preferences(bad)

    def test_prices_respect_dates_and_conversion_and_no_access(self):
        rows = [SimpleNamespace(item_code="米", uom="袋", valid_from=MON, valid_upto=MON, price_list_rate=20)]
        frappe = SimpleNamespace(has_permission=Mock(return_value=True), get_list=Mock(return_value=rows),
            get_meta=lambda dt: SimpleNamespace(has_field=lambda f: True),
            db=SimpleNamespace(get_value=lambda *a: "CNY", get_single_value=lambda *a: "采购价"))
        library = SimpleNamespace(configured_conversion=lambda *a: 5, conversion_rows=lambda items: {})
        with patch.dict(sys.modules, {"frappe": frappe, "tongjianyun.ingredient_library": library}):
            week = SimpleNamespace(company="本园")
            currency, rates = _prices(week, {"米": "米"}, [MON,TUE])
            self.assertEqual((currency, rates), ("CNY", {(MON, "米"): D(4)}))
            filters = frappe.get_list.call_args.kwargs["filters"]
            self.assertEqual(filters["currency"], "CNY")
            self.assertEqual(filters["supplier"], ["is", "not set"])
            frappe.has_permission.return_value = False
            self.assertEqual(_prices(week, {"米":"米"}, [MON]), ("", {}))
            frappe.get_list.assert_called_once()

    def test_reservations_cap_lots_and_expired_and_other_warehouses_do_not_count(self):
        week = SimpleNamespace(company="本园", raw_material_warehouse="原料", get=lambda key: "本食堂")
        site = SimpleNamespace(company="本园", raw_warehouse="原料", is_permitted=lambda: True)
        frappe = SimpleNamespace(has_permission=Mock(return_value=True), get_doc=lambda *a: site,
            get_list=Mock(return_value=[SimpleNamespace(item_code="米")]))
        utils = SimpleNamespace(cint=int, getdate=lambda v=MON: date.fromisoformat(v))
        common = SimpleNamespace(CANTEEN="canteen", active_policy=lambda *a,**kw: None)
        balances = {("原料","a","r"):D(4), ("原料","b","r"):D(6), ("原料","c","r"):D(9), ("其他","c","r"):D(8)}
        lots = {(k,"r"):SimpleNamespace(item_code="米", manufactured_on="2026-12-01", expires_on=v)
                for k,v in (("a", MON), ("b", "2027-01-01"), ("c","2026-12-13"))}
        inventory = SimpleNamespace(live_movements=lambda *a,**kw: [], lot_balances=lambda x: (balances,lots))
        claims = SimpleNamespace(build_claim_context=lambda *a: {},
            physical_pools=lambda *a: ({("米","原料"):D(2)}, {("米","原料"):D(5)}, []))
        with patch.dict(sys.modules, {"frappe":frappe, "frappe.utils":utils, "tongjianyun.meal_stock_claims":claims,
                                      "tongjianyun.canteen_ops":SimpleNamespace(common=common, inventory=inventory)}):
            self.assertEqual(_lots(week, {"米":1}), {"米":[(MON,True,D(1)),("2027-01-01",False,D(6))]})
            frappe.has_permission.return_value = False
            self.assertIsNone(_lots(week, {"米":1}))
            frappe.get_list.assert_called_once()
