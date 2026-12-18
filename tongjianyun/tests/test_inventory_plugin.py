"""Run with temporary private storage only, no school server or host framework."""

import csv
import io
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from werkzeug.test import Client

from tongjianyun.tongjianyun_supervision.returns_plugin import (
    inventory as stock,
    stock_report as report,
    store,
)
from tongjianyun.tongjianyun_supervision.returns_plugin.web import App, ROOT

NOW = datetime(2026, 12, 18, 2, 0, tzinfo=stock.UTC)
API = ROOT + "api/stock/"
LOGIN = {"login": "reviewer", "password": "local-test-fixture"}
USER = LOGIN["login"]


def event(n, kind="入库", qty="10", **extra):
    record = dict(
        seq=n,
        id=f"event{n}",
        at=(NOW - timedelta(minutes=2)).isoformat(),
        ref=f"单号{n}",
        kind=kind,
        code="R1",
        lot="A1",
        canteen="中心食堂",
        warehouse="原料仓",
    )
    if qty is not None:
        record["qty"] = qty
    if kind in {"期初", "入库"}:
        record.update(food="大米", supplier="示例商", unit="kg", expiry="2026-12-25", rate="4.125")
    return {**record, **extra}


def payload(*events, school="A", through=None, as_of=NOW):
    return {
        "school": school,
        "events": list(events),
        "as_of": as_of.isoformat(),
        "through": through if through is not None else events[-1]["seq"],
    }


@pytest.fixture
def db(tmp_path):
    home = tmp_path / "private"
    store.initialize(home)
    with closing(store.connect(home)) as conn:
        store.account(conn, USER, LOGIN["password"])
        for school in "ABC":
            stock.register(conn, school, school + "学校")
        stock.grant(conn, USER, "A", stock.GRANTS)
        yield conn


def test_contiguous_replay_gap_backfill_and_heartbeat(db):
    opening = payload(event(1, "期初"))
    assert stock.sync(db, opening)["added"] == 1
    assert stock.sync(db, opening)["added"] == 0
    with pytest.raises(stock.Gap):
        stock.sync(db, payload(event(2, "出库", 3), event(4, "损耗", 1)))
    status = report.report(db, USER, {}, now=NOW)
    assert status["sync"][0]["sync"] == "待补传"
    assert status["rows"][0]["qtyByUnit"] == {"kg": "10"}
    assert stock.sync(db, payload(event(2, "出库", 3)))["gap"]
    assert stock.sync(db, payload(through=2))["gap"]
    stock.sync(db, payload(event(2, "出库", 3), event(3, "领料退库", 1), event(4, "损耗", 1)))
    assert report.report(db, USER, {}, now=NOW)["sync"][0]["sync"] == "已同步"
    late = NOW + timedelta(minutes=16)
    assert report.report(db, USER, {}, now=late)["sync"][0]["sync"] == "同步超时"
    assert stock.sync(db, payload(through=4, as_of=late), now=late)["added"] == 0
    assert report.report(db, USER, {}, now=late)["sync"][0]["sync"] == "已同步"
    with pytest.raises(ValueError):
        stock.sync(db, payload(through=4))
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "7"


def test_reject_overwrite_duplicates_and_bad_batch_atomically(db):
    stock.sync(db, payload(event(1)))
    for bad in [
        event(1, qty="11"),
        event(2, id="event1"),
        event(2, school="B"),
        event(2, kind="期初"),
        event(2, kind="验收拒收"),
        event(2, unit="袋"),
        event(2, rate="2"),
        event(2, qty="-3"),
        event(2, at="2026-12-18"),
        event(2, at="2026-12-18T02:01:00Z"),
        event(2, expiry="2026-12-26"),
        event(2, kind="解除预留", qty="1"),
    ]:
        with pytest.raises(ValueError):
            stock.sync(db, payload(bad))
    with pytest.raises(ValueError):
        stock.sync(db, payload(event(2, "出库", 2), event(3, "出库", 0)))
    with pytest.raises(ValueError):
        stock.sync(db, payload(through=1, as_of=NOW + timedelta(seconds=1)), now=NOW)
    assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 1
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "10"


def test_business_signs_reservation_counts_and_trace(db):
    stock.sync(
        db,
        payload(
            event(1),
            event(2, "出库", 3),
            event(3, "采购退货", 2),
            event(4, "领料退库", 1),
            event(5, "预留", 2),
            event(6, "盘点", 4),
        ),
    )
    lot = report.report(db, USER, {"view": "lots"}, now=NOW)["rows"][0]
    assert lot["qty"] == "6" and lot["available"] == "4" and lot["difference"] == "-2"
    assert lot["flags"] == ["账实差异", "临期"]
    assert lot["amount"] == "24.75"
    stock.sync(
        db,
        payload(
            event(7, "入库", 2), event(8, "盘点调整", None), event(9, "解除预留", 1), event(10, "隔离", None)
        ),
    )
    lot = report.report(db, USER, {"view": "lots"}, now=NOW)["rows"][0]
    assert lot["qty"] == "6" and lot["difference"] == "0" and lot["available"] == "0"
    assert "隔离" in lot["flags"]
    stock.sync(db, payload(event(11, "解除隔离", None), event(12, "核价", None, rate="3.005")))
    record = report.detail(db, USER, lot["id"], {"page": 2, "size": 10})
    assert record["trend"][-1]["balance"] == "6"
    assert record["events"][0]["delta"] == "-3" and record["total"] == 12
    assert record["amount"] == "18.03"
    assert report.report(db, USER, {"view": "lots"}, now=NOW)["rows"][0]["available"] == "5"


def test_flags_aggregates_and_units(db):
    stock.sync(
        db,
        payload(
            event(1, qty="1.005", rate=3),
            event(2, lot="A2", unit="袋", expiry="2026-12-17"),
            event(3, lot="A3", expiry="", rate=None),
            event(4, "出库", 4, lot="A4", unit="kg", food="大米"),
            event(5, lot="A5", expiry="2026-12-26"),
            event(6, "预留", 11, lot="A5"),
        ),
    )
    group = report.report(db, USER, {}, now=NOW)
    assert group["summary"]["qtyByUnit"] == {"kg": "17.005", "袋": "10"}
    assert group["counts"] == {"schools": 1, "foods": 2, "lots": 5, "alerts": 5}
    assert group["summary"]["foods"] == 1 and group["summary"]["amount"] is None

    def find(issue):
        return report.report(db, USER, {"view": "alerts", "issue": issue}, now=NOW)["rows"][0]

    for issue in ["过期", "缺效期", "负库存", "超额预留"]:
        assert find(issue)["available"] == "0"
    assert find("临期")["amount"] == "3.02"
    assert (
        report.report(
            db, USER, {"q": "a3", "supplier": "示例商", "school": "A", "warehouse": "原料仓"}, now=NOW
        )["summary"]["lots"]
        == 1
    )


def test_unconnected_zero_and_known_zero_lots_are_distinct(db):
    empty = report.report(db, USER, {})
    assert empty["summary"] is None and empty["rows"][0]["lots"] is None
    stock.sync(db, payload(through=0))
    assert report.report(db, USER, {})["summary"]["amount"] == "0.00"
    stock.sync(db, payload(event(1), event(2, "出库", 10)))
    assert report.report(db, USER, {})["summary"]["lots"] == 0
    assert report.report(db, USER, {"empty": "1"})["summary"]["lots"] == 1


def test_separate_live_grants_and_masked_csv(db, tmp_path):
    stock.sync(db, payload(event(1, food="=notAFormula")))
    stock.sync(db, payload(event(1, rate="99.91", supplier="第二校的供应商"), school="B"))
    store.grant(db, USER, "B", store.PERMISSIONS)
    client = Client(App(tmp_path / "private"))
    assert client.get(API + "list").status_code == 401
    assert client.post(ROOT + "api/login", headers={"X-Returns": "1"}, json=LOGIN).status_code == 204
    assert client.head(ROOT).headers["X-TJY-Stock"] == "1"
    assert all(
        client.get(ROOT + url).status_code == 200 for url in ("stock/", "stock/stock.js", "stock/stock.css")
    )
    assert "第二校" not in str(client.get(API + "list").json)
    assert client.get(API + "lot/2").status_code == 404
    assert client.get(API + "export?school=B").status_code == 403
    stock.grant(db, USER, "B", {"查看"})
    result = client.get(API + "list?view=foods").json
    assert result["summary"]["amount"] is None and not result["exportable"]
    assert result["rows"][0]["schools"] == 2
    assert client.get(API + "export").status_code == 403
    contents = client.get(API + "lot/2").json
    assert contents["amount"] is None and "rate" not in contents and "99.91" not in str(contents)
    stock.grant(db, USER, "B", {"查看", "导出"})
    raw = client.get(API + "export").data.decode("utf-8-sig")
    assert "库存金额" not in raw and "单价" not in raw and "99.91" not in raw
    assert "'=notAFormula" in raw
    rows = list(csv.DictReader(io.StringIO(client.get(API + "export?school=A").data.decode("utf-8-sig"))))
    assert rows[0]["账存金额（元）"] == "41.25" and len(rows) == 1
    stock.grant(db, USER, "B", set())
    assert client.get(API + "lot/2").status_code == 404
    assert client.get(API + "list?view=unknown").status_code == 400
    with pytest.raises(ValueError):
        stock.grant(db, USER, "B", {"导出"})


def test_push_key_never_grants_read_and_is_bound_to_school(db, tmp_path):
    client = Client(App(tmp_path / "private"))
    key = stock.rotate_key(db, "A")
    headers = {"Authorization": "Bearer " + key}

    def push(body):
        return client.post(API + "sync", json=body, headers=headers)

    assert client.get(API + "list", headers=headers).status_code == 401
    assert client.post(API + "sync", json=payload(event(1))).status_code == 401
    assert push(payload(event(1), school="B")).status_code == 401
    assert push(payload(event(1))).json["added"] == 1
    assert push(payload(event(1))).json["added"] == 0
    assert push(payload(event(2, "出库", 3), through=4)).status_code == 409
    progress = client.get(API + "cursor", headers=headers).json
    assert progress["through"] == 1 and progress["missing_through"] == 4 and progress["school"] == "A"
    assert push(payload(event(2, "验收拒收", 2))).status_code == 400
    stock.rotate_key(db, "A")
    assert push(payload(event(2))).status_code == 401
    assert client.get(API + "cursor", headers=headers).status_code == 401


def test_missing_metadata_can_only_be_supplemented(db):
    stock.sync(db, payload(event(1, supplier="", expiry="")))
    stock.sync(db, payload(event(2, "补录批次", None, supplier="示例商", expiry="2027-01-01")))
    lot = report.report(db, USER, {"view": "lots"}, now=NOW)["rows"][0]
    assert lot["supplier"] == "示例商" and lot["available"] == "10" and not lot["flags"]
    with pytest.raises(ValueError):
        stock.sync(db, payload(event(3, "补录批次", None, expiry="2027-01-02")))
