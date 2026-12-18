"""Outbound records, cumulative meal requisitions and access to original evidence."""

import base64
import csv
import io
from contextlib import closing
from datetime import datetime

import pytest
from werkzeug.test import Client

from tongjianyun.tongjianyun_supervision.returns_plugin import (
    inventory,
    issue_report as report,
    issues,
    losses,
    store,
)
from tongjianyun.tongjianyun_supervision.returns_plugin.web import App, ROOT

NOW = datetime(2026, 4, 18, 8, tzinfo=inventory.UTC)
API = ROOT + "api/issues/"
USER = "inspector"
LOGIN = {"login": USER, "password": "local-issue-fixture"}
MEAL = dict(
    menu="第16周食谱-v1", service_day="2026-04-17", meal="午餐", purpose="午餐备料", recipient="赵老师"
)


def event(seq, kind="出库", qty=1, **fields):
    row = dict(
        seq=seq,
        id=str(seq),
        kind=kind,
        at="2026-04-17T09:00:00+08:00",
        ref=f"D-{seq}",
        operator="王老师",
        canteen="中心食堂",
        warehouse="原料仓",
        code="F01",
        lot="L1",
    )
    if qty is not None:
        row["qty"] = qty
    if kind == "入库":
        row.update(food="大米", unit="kg", category="粮油", spec="一级", rate="4.50", expiry="2026-04-30")
    return {**row, **fields}


def push(db, *events, school="A"):
    return inventory.sync(
        db,
        dict(school=school, events=list(events), through=events[-1]["seq"], as_of=NOW.isoformat()),
        now=NOW,
    )


@pytest.fixture
def db(tmp_path):
    home = tmp_path / "store"
    store.initialize(home)
    with closing(store.connect(home)) as db:
        store.account(db, USER, LOGIN["password"])
        for school in "AB":
            inventory.register(db, school, school + "学校")
        issues.grant(db, USER, "A", issues.PERMISSIONS)
        yield db


def test_document_snapshots_dedup_and_search(db):
    events = [
        event(1, "入库", 100),
        event(2, "入库", 20, lot="L2", food="牛奶", code="F02", category="奶类", unit="盒", rate="2.555"),
        event(3, qty=5, **MEAL),
        event(4, qty=3, ref="D-3", lot="L2", code="F02", **MEAL),
        event(5, "核价", None, rate=33),
    ]
    push(db, *events)
    assert push(db, *events)["added"] == 0
    data = report.report(db, USER, {})
    assert data["summary"]["docs"] == 1 and data["summary"]["amount"] == "30.17"
    assert data["summary"]["requisition"]["amount"] == "30.17" and data["rows"][0]["count"] == 2
    row = report.detail(db, USER, 1)
    assert row["quantities"] == {"kg": "5", "盒": "3"}
    first = row["lines"][0]
    assert (first["receipt"], first["rate"], first["before"], first["balance"]) == ("D-1", "4.5", "100", "95")
    assert first["variance"] is None
    assert report.report(db, USER, {"q": "D-1"})["rows"][0]["count"] == 1
    for q in ("d-3", "赵老师", "王老师", "第16周", "大米", "L2"):
        assert report.report(db, USER, {"q": q})["total"] == 1
    assert (
        report.report(db, USER, {"category": "奶类", "view": "foods", "group": "批次"})["rows"][0]["qty"]
        == "3"
    )
    assert report.report(db, USER, {"start": "2026-04-18"})["total"] == 0


def test_multi_lot_multi_warehouse_cumulative_comparison_and_rollback(db):
    push(
        db,
        event(1, "入库", 20),
        event(2, "入库", 25, warehouse="备料仓"),
        event(3, qty=6, planned_qty="10", **MEAL),
        event(4, qty=5, warehouse="备料仓", **MEAL),
    )
    assert report.detail(db, USER, 1)["lines"][0]["variance"] == "-4"
    second = report.detail(db, USER, 2)["lines"][0]
    assert (second["issued"], second["planned"], second["variance"]) == ("11", "10", "1")
    assert second["flags"] == ["超量出库"]
    with pytest.raises(ValueError):
        push(db, event(5, qty=1, **MEAL), event(6, qty=1, planned_qty=12, **MEAL))
    assert db.execute("SELECT issued FROM issue_usage").fetchone()[0] == "11"
    assert db.execute("SELECT qty FROM stock_lots WHERE warehouse='原料仓'").fetchone()[0] == "14"
    push(
        db,
        event(5, planned_qty=8, **{**MEAL, "meal": "晚餐"}),
        event(6, planned_qty=1, **{**MEAL, "menu": "第16周食谱-v2"}),
    )
    assert report.report(db, USER, {"view": "alerts"})["total"] == 1
    with pytest.raises(ValueError):
        push(db, event(7, planned_qty="1"))
    push(db, event(1, "入库", 20), event(2, qty=3, planned_qty=5, **MEAL), school="B")
    assert db.execute("SELECT issued FROM issue_usage WHERE school='B'").fetchone()[0] == "3"


def test_distinct_types_without_double_posting(db):
    push(
        db,
        event(1, "入库", 50),
        event(2, "调出", 2),
        event(3, "调入", 2),
        event(4, "采购退货", 1),
        event(5, "损耗", 2, loss_reason="储存不当"),
        event(6, "耗用", 2),
        event(7, "盘点", 44),
        event(8, "盘点调整", None),
        event(9, "盘点", 42),
        event(10, "盘点调整", None, confirmed_loss=True),
        event(11, qty=1, **MEAL),
        event(12, qty=1, issue_type="其他出库"),
    )
    data = report.report(db, USER, {})
    assert {r["kind"] for r in data["rows"]} == set(issues.TYPES)
    assert data["total"] == 6 and data["summary"]["amount"] == "40.50"
    assert data["summary"]["requisition"]["amount"] == "4.50"
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "40"
    assert report.report(db, USER, {"kind": "损耗出库"})["total"] == 2
    assert report.report(db, USER, {"q": "D-8"})["total"] == 0
    with pytest.raises(ValueError):
        push(db, event(13, issue_type="损耗出库"))


def test_exception_view_history_trend_and_export(db):
    push(
        db,
        event(1, "入库", 30, expiry="2026-04-17"),
        event(2, "入库", 2, lot="L2", expiry="2026-04-16"),
        event(3, qty=1, **MEAL),
        event(4, ref="D-3", lot="L2", qty=3, issue_type="领料出库"),
        event(5, qty=1, at="2026-04-18T11:00:00+08:00", purpose="=formula()"),
    )
    assert report.report(db, USER, {"alert": "过期食材"})["total"] == 2
    r = report.report(db, USER, {"alert": "负库存"})
    assert r["total"] == 1 and r["rows"][0]["count"] == 1
    assert report.detail(db, USER, r["rows"][0]["doc"])["count"] == 2
    assert "用途缺失" in r["rows"][0]["flags"]
    school = report.report(db, USER, {"view": "schools"})["rows"][0]
    assert [t["quantities"]["kg"] for t in school["trend"]] == ["4", "1"]
    assert school["alerts"] == 2
    rows = list(csv.DictReader(io.StringIO(report.export(db, USER, {"view": "alerts"}).decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[0]["用途"] == "'=formula()"
    assert rows[1]["入库单号"] == "D-2" and rows[1]["变动后"] == "-1"


def test_legacy_price_is_not_inferred_and_receipts_must_match(db, tmp_path):
    push(db, event(1, "入库", 20), event(2, "入库", 10), event(3), event(4, "核价", None, rate=88))
    assert report.detail(db, USER, 1)["lines"][0]["receipt"] is None
    with db:
        db.execute("DELETE FROM issue_lines")
        db.execute("DELETE FROM issue_docs")
    store.initialize(tmp_path / "store")
    store.initialize(tmp_path / "store")
    result = report.report(db, USER, {})
    assert result["total"] == 1 and result["rows"][0]["legacy"] and result["summary"]["amount"] is None
    with pytest.raises(ValueError):
        push(db, event(5, "入库", 10, lot="L2"), event(6, receipt_seq=5))
    push(db, event(5, receipt_seq=2))
    assert report.detail(db, USER, 2)["lines"][0]["receipt"] == "D-2"


def test_school_coverage_does_not_invent_zero_or_expose_outside_schools(db):
    push(db, event(1, "入库", 15), event(2))
    assert report.report(db, USER, {"view": "schools"})["total"] == 1
    issues.grant(db, USER, "B", {"查看"})
    grouped = report.report(db, USER, {"view": "schools"})
    assert grouped["summary"]["schools"] == 1 and grouped["total"] == 2
    assert grouped["rows"][1]["sync"] == "未接入"
    assert grouped["rows"][1]["amount"] is None and grouped["rows"][1]["docs"] is None
    assert report.report(db, USER, {"view": "schools", "school": "B"})["rows"][0]["school"] == "B"
    assert report.report(db, USER, {"view": "schools", "q": "大米"})["total"] == 1


def test_live_cross_school_evidence_and_permissions(db, tmp_path):
    push(db, event(1, "入库", 10), event(2, qty=2, **MEAL))
    push(db, event(1, "入库", 10, rate="66.66"), event(2, operator="第二校经办"), school="B")
    losses.grant(db, USER, "B", losses.PERMISSIONS)
    inventory.grant(db, USER, "B", inventory.GRANTS)
    client = Client(App(tmp_path / "store"))
    assert client.head(ROOT).headers["X-TJY-Issues"] == "1"
    for filename in ("issues/", "issues/issues.js", "issues/issues.css", "journal.js"):
        assert client.get(ROOT + filename).status_code == 200
    assert client.get(API + "list").status_code == 401
    assert client.post(ROOT + "api/login", json=LOGIN, headers={"X-Returns": "1"}).status_code == 204
    assert client.get(API + "doc/2").status_code == 404
    assert "B学校" not in str(client.get(API + "list").json)
    assert client.get(API + "export?school=B").status_code == 403
    blob = b"\x89PNG\r\n\x1a\n-sample"
    payload = dict(
        seq=2,
        school="A",
        at=NOW.isoformat(),
        id="note-1",
        kind="审核通过",
        operator="周老师",
        result="已确认",
        files=[{"name": "出库.png", "base64": base64.b64encode(blob).decode()}],
    )
    headers = {"Authorization": "Bearer " + inventory.rotate_key(db, "A")}
    assert client.post(API + "note", json=payload).status_code == 401
    assert client.post(API + "note", json={**payload, "school": "B"}, headers=headers).status_code == 401
    assert client.post(API + "note", json=payload, headers=headers).json == {"added": 1}
    assert client.post(API + "note", json=payload, headers=headers).json == {"added": 0}
    assert client.get(API + "doc/1").json["reviewer"] == "周老师"
    assert client.get(API + "doc/1/proof/1?preview=1").data == blob
    with pytest.raises(ValueError):
        push(db, event(3, ref="D-2", **MEAL))
    issues.grant(db, USER, "B", {"查看"})
    assert client.get(API + "doc/2/proof/1").status_code == 404
    assert client.get(API + "export").status_code == 403
    obj = client.get(API + "doc/2").json
    assert "rate" not in obj["lines"][0] and "66.66" not in str(obj)
    assert client.get(API + "list").json["summary"]["amount"] is None
    issues.grant(db, USER, "B", {"查看", "导出"})
    csv_data = client.get(API + "export").data.decode("utf-8-sig")
    assert "单价" not in csv_data and "66.66" not in csv_data and "第二校经办" in csv_data
    issues.grant(db, USER, "A", {"查看"})
    assert "files" not in client.get(API + "doc/1").json
    assert client.get(API + "doc/1/proof/1?preview=1").status_code == 404
    issues.grant(db, USER, "A", set())
    assert client.get(API + "doc/1").status_code == 404
    for bad in ("start=2026-02-02&end=2026-01-01", "view=unavailable", "group=unknown", "size=0"):
        assert client.get(API + "list?" + bad).status_code == 400
