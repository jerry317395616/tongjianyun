import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

base = Path(__file__).parents[1] / "tongjianyun_intelligence"
spec = spec_from_file_location("intelligence_rules", base / "rules.py")
r = module_from_spec(spec)
spec.loader.exec_module(r)


def test_menu_has_only_existing_local_targets():
    doc = json.loads(
        next((base / "sidebar").rglob("*.json")).read_text(encoding="utf-8")
    )
    routes = [i.get("route", "") for i in doc["items"]]
    assert len(routes) == len(set(routes)) == 24
    assert all(p[-1] in routes for p in r.PROFILES)
    assert all(i["link_to"] == "ai-center" for i in doc["items"])
    assert not r.DEFAULT["enabled"] and r.DEFAULT["hour"] == 8


def test_no_alerts_for_missing_or_disabled_sources():
    facts = {
        "vision": {"待核验": None},
        "patrol": {"待确认报警": 0},
        "menu": {"偏离参考指标": 2},
    }
    assert not r.findings(facts, {**r.DEFAULT, "disabled": ["menu"]})
    assert not r.findings(facts, {**r.DEFAULT, "limit": 3})
    assert not r.findings(facts, {**r.DEFAULT, "triggers": []})
    assert r.findings(facts, r.DEFAULT)[0]["count"] == 2


def test_partial_coverage_and_unknown_kitchen_totals():
    rows = [dict(meal="午餐", batch="1", reported=0, detected=0)]
    kitchen = {"午餐": {"actual": 7}}
    assert r.compare(rows, kitchen, ["1", "2"])[0]["gap"] is None
    assert r.compare(rows * 2, kitchen, ["1", "2"])[0]["gap"] is None
    assert r.compare(rows, {}, ["1"])[0]["gap"] is None
    result = r.compare(rows, kitchen, ["1"])[0]
    assert result["reported"] == result["detected"] == 0 and result["gap"] == 7


def test_scenario():
    assert r.forecast(30, 10, 2.50, 20, 10)["推演食材费"] == 1000
    assert r.forecast(30, 10, 2.50, -10, 0)["预算变化"] == -75


@pytest.mark.parametrize(
    "args",
    [
        (0, 3, 1, 10, 0),
        (1, 1, 1, 0, 100),
        (False, 1, 1, 0, 0),
        (1, 2, float("nan"), 0, 0),
    ],
)
def test_bad_scenario(args):
    with pytest.raises(ValueError):
        r.forecast(*args)
