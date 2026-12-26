import json
from datetime import datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

spec = spec_from_file_location("patrol_rules", Path(__file__).parents[1] / "tongjianyun_patrol/rules.py")
r = module_from_spec(spec)
spec.loader.exec_module(r)


def test_no_cloud_defaults_and_scoped_rules():
    config = r.defaults()
    assert not config["reports"] and not config["alert_users"]
    config["rules"][0]["zones"] = "烹饪间、备餐间"
    config["cameras"]["point"] = dict(enabled=True, rule_ids=["no_hat"])
    with pytest.raises(ValueError):
        r.normalize(config, {"point": "仓库"})
    cfg = r.normalize(config, {"point": "备餐间"})
    assert [a["id"] for a in r.for_point(cfg, "point", "备餐间")] == ["no_hat"]
    assert not r.for_point(cfg, "point", "食材仓库")
    with pytest.raises(ValueError):
        r.normalize(config, {"another": "备餐间"})


@pytest.mark.parametrize(
    "change",
    [
        {"interval": 0},
        {"interval": True},
        {"start": "29:00"},
        {"masks": [[-1, 0, 5, 5]]},
        {"crop": [0, 0, 100, 0]},
        {"enabled": 1},
        {"rule_ids": ["other"]},
        {"motion_gap": 2},
    ],
)
def test_policy_rejects_unsafe_controls(change):
    with pytest.raises(ValueError):
        r.strategy(change, {"no_hat"})


def test_vision_reply_never_invents_a_pass():
    checks = [{"id": "no_hat"}, {"id": "rodent"}]
    a = dict(id="no_hat", status="疑似", reason="未见工作帽")
    b = dict(id="rodent", status="无法判断", reason="无法看到地面")
    for rows in ([a], [a, a], [a, b, b], [dict(a, status="OK"), b], [dict(a, id="another"), b]):
        with pytest.raises(ValueError):
            r.parse(json.dumps(dict(checks=rows)), checks)
    assert [x["id"] for x in r.parse(json.dumps(dict(checks=[b, a])), checks)] == ["no_hat", "rodent"]


def test_high_risk_immediate_and_conflicting_followup():
    checks = [x for x in r.defaults()["rules"] if x["id"] in ("no_hat", "rodent")]
    bad = [dict(id=rule["id"], status="疑似") for rule in checks]
    assert r.decisions(checks, bad) == (["rodent"], True, False)
    assert r.decisions(checks, bad, bad) == (["no_hat", "rodent"], False, False)
    good = [dict(x, status="正常") for x in bad]
    assert r.decisions(checks, good, bad) == ([], False, True)
    assert r.decisions(checks, good) == ([], False, False)
    assert r.decisions(checks, [dict(bad[0], status="无法判断"), good[1]]) == ([], True, True)


def test_fee_estimation_uses_cached_tokens_and_time():
    assert r.yuan(r.cost(1200, 0, 200, False)) == 0.002
    assert r.yuan(r.cost(1200, 100, 200, True)) == 0.003804
    assert r.reserve("中文", 3, 600) > r.cost(3072, 0, 600, True)
    monday = datetime(2026, 12, 28, 9, 0)
    assert r.peak(monday)
    assert not r.peak(monday, holidays=["2026-12-28"])
    assert not r.peak(monday.replace(hour=12))
    assert not r.peak(monday.replace(day=27))
    assert r.peak(monday.replace(hour=1), tz="UTC")


def test_no_person_is_not_a_pass_or_an_excuse_to_skip_rodents():
    checks = [x for x in r.defaults()["rules"] if x["id"] in ("no_hat", "no_mask")]
    clear = [dict(id=x["id"], status="不适用", reason="区域内无人") for x in checks]
    rows = r.parse(json.dumps(dict(checks=clear)), checks)
    assert r.decisions(checks, rows) == ([], False, False)
    assert r.decisions(checks, rows, [dict(x, status="疑似") for x in rows]) == ([], False, True)
    with pytest.raises(ValueError):
        r.parse(json.dumps(dict(checks=[dict(clear[0], id="rodent")])), [{"id": "rodent"}])


def test_recheck_only_accepts_a_specific_followup_frame():
    checks = [{"id": "no_hat"}]

    def result(frame):
        row = dict(id="no_hat", status="疑似", frame=frame, reason="可见头部未戴帽")
        return r.parse(json.dumps(dict(checks=[row])), checks, review=True)[0]

    for bad in (1, None, 0, 4, True, "2"):
        assert result(bad)["status"] == "无法判断"
    for n in (2, 3):
        assert result(n)["status"] == "疑似" and result(n)["frame"] == n
