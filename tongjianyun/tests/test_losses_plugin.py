"""School-scoped loss history, price snapshots, rules and denominator regression tests."""

import base64
import csv
import io
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from werkzeug.test import Client

from tongjianyun.tongjianyun_supervision.returns_plugin import (
    counts,
    inventory as stock,
    loss_report as report,
    losses,
    store,
)
from tongjianyun.tongjianyun_supervision.returns_plugin.web import App, ROOT

NOW = datetime(2026, 4, 5, 5, tzinfo=stock.UTC)
LOGIN = {"login": "auditor", "password": "local-loss-fixture"}
USER = LOGIN["login"]
API = ROOT + "api/losses/"


def event(seq, kind="损耗", qty=1, **kwargs):
    r = dict(
        seq=seq,
        id="ev-" + str(seq),
        kind=kind,
        ref=f"D-{seq}",
        at=(NOW - timedelta(hours=2)).isoformat(),
        code="F1",
        lot="L1",
        operator="张老师",
        warehouse="原料仓",
        canteen="一食堂",
    )
    if qty is not None:
        r["qty"] = qty
    if kind == "入库":
        r.update(rate="4.5", category="蔬菜", food="菠菜", unit="kg", spec="一级")
    return {**r, **kwargs}


def push(db, *rows, school="A"):
    return stock.sync(
        db, dict(school=school, events=list(rows), through=rows[-1]["seq"], as_of=NOW.isoformat()), now=NOW
    )


@pytest.fixture
def db(tmp_path):
    home = tmp_path / "home"
    store.initialize(home)
    with closing(store.connect(home)) as db:
        store.account(db, USER, LOGIN["password"])
        for school in "ABC":
            stock.register(db, school, school + "学校")
        losses.grant(db, USER, "A", losses.PERMISSIONS)
        yield db


def test_posting_snapshot_links_replay_and_cost_rate(db):
    rows = [
        event(1, "入库", 100),
        event(2, "出库", 3),
        event(3, "耗用", 18),
        event(4, qty=2, issue_seq=2, loss_reason="加工损耗", method="分类处理"),
        event(5, "核价", None, rate=100),
        event(6, "采购退货", 3),
    ]
    push(db, *rows)
    assert push(db, *rows)["added"] == 0
    result = report.report(db, USER, {}, now=NOW)
    assert result["summary"]["rate"] == "10.00" and result["summary"]["amount"] == "9.00"
    assert result["summary"]["docs"] == 1 and result["counts"]["alerts"] == 0
    d = report.detail(db, USER, 1)
    line = d["lines"][0]
    assert (line["before"], line["balance"], line["spec"], line["rate"]) == ("79", "77", "一级", "4.5")
    assert line["receipt"] == "D-1" and line["issue"] == "D-2" and line["method"] == "分类处理"
    assert report.report(db, USER, {"view": "foods", "category": "蔬菜"}, now=NOW)["rows"][0]["qty"] == "2"
    assert report.report(db, USER, {"reason": "加工损耗"}, now=NOW)["summary"]["rate"] is None
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "74"


def test_only_explicit_negative_adjustments_are_losses(db):
    push(
        db,
        event(1, "入库", 20),
        event(2, "盘点", 15),
        event(3, "盘点调整", None),
        event(4, "盘点", 12),
        event(5, "盘点调整", None, confirmed_loss=True),
    )
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "12"
    assert report.report(db, USER, {})["summary"]["docs"] == 1
    row = report.detail(db, USER, 1)["lines"][0]
    assert row["qty"] == "3" and row["reason"] == "盘亏确认" and row["count_ref"] == "D-4"
    for bad in (
        event(6, loss_reason="盘亏确认"),
        event(6, count_seq=4),
        event(6, "耗用", 2, loss_reason="加工损耗"),
        event(6, receipt_seq=2),
        event(6, loss_reason="非法类别"),
    ):
        with pytest.raises(ValueError):
            push(db, bad)
    with pytest.raises(ValueError):
        push(db, event(6, "盘点", 13), event(7, "盘点调整", None, confirmed_loss=True))
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "12"


def test_frequency_crosses_month_boundary_and_deduplicates_documents(db):
    losses.policy(db, "A", "*", "2026-01-01", "50", 8, 14)
    losses.policy(db, "A", "蔬菜", "2026-01-01", "10", 3, 7)
    early = "2026-03-31T06:00:00+08:00"
    push(
        db,
        event(1, "入库", 100, at=early),
        event(2, at=early),
        event(3, at=early, ref="D-2"),
        event(4, loss_reason="储存不当"),
        event(5, qty=10),
    )
    data = report.report(db, USER, {"start": "2026-04-01", "view": "records"}, now=NOW)
    assert data["total"] == 2
    assert set(data["rows"][0]["flags"]) == {"频繁损耗", "高损耗", "原因缺失"}
    assert not data["rows"][1]["flags"]
    assert report.detail(db, USER, data["rows"][0]["doc"])["lines"][0]["times"] == 3
    assert report.report(db, USER, {"view": "alerts", "alert": "频繁损耗"})["total"] == 1
    with pytest.raises(ValueError):
        losses.policy(db, "A", "蔬菜", "2026-01-01", "20")
    assert report.report(db, USER, {"q": "D-2"})["rows"][0]["count"] == 2


def test_weighted_regional_ranking_requires_complete_priced_consumption(db):
    losses.grant(db, USER, "B", losses.PERMISSIONS)
    push(db, event(1, "入库", 100, rate="1"), event(2, "耗用", 90), event(3, qty=10))
    push(db, event(1, "入库", 30, rate="2"), event(2, "耗用", 5), event(3, qty=5), school="B")
    result = report.report(db, USER, {"view": "schools"}, now=NOW)
    assert result["summary"]["rate"] == "16.67"
    assert [(x["school"], x["rank"]) for x in result["rows"]] == [("B", 1), ("A", 2)]
    losses.grant(db, USER, "C", losses.PERMISSIONS)
    push(db, event(1, "入库", 10), event(2), school="C")
    result = report.report(db, USER, {"view": "schools"}, now=NOW)
    assert result["summary"]["rate"] is None and result["rows"][-1]["rank"] is None
    with pytest.raises(stock.Gap):
        push(db, event(5, qty=1))
    result = report.report(db, USER, {"view": "schools", "school": "A"}, now=NOW)
    assert result["rows"][0]["rank"] is None and result["summary"]["rate"] is None


def test_migration_does_not_reprice_older_events(db, tmp_path):
    push(db, event(1, "入库", 80), event(2, "耗用", 20), event(3), event(4, "核价", None, rate=256))
    with db:
        db.execute("DELETE FROM loss_lines")
        db.execute("DELETE FROM loss_docs")
    store.initialize(tmp_path / "home")
    store.initialize(tmp_path / "home")
    result = report.report(db, USER, {}, now=NOW)
    assert result["total"] == 1 and result["rows"][0]["legacy"]
    assert result["summary"]["amount"] is None and result["summary"]["rate"] is None
    assert report.detail(db, USER, 1)["lines"][0]["rate"] is None


def test_scope_credentials_prices_csv_and_attachments(db, tmp_path):
    push(db, event(1, "入库", 50), event(2, reason="=formula()"))
    push(db, event(1, "入库", 80, rate="88.83"), event(2, operator="第二校用户"), school="B")
    stock.grant(db, USER, "B", stock.GRANTS)
    counts.grant(db, USER, "B", counts.PERMISSIONS)
    client = Client(App(tmp_path / "home"))
    assert client.get(API + "list").status_code == 401
    assert client.head(ROOT).headers["X-TJY-Losses"] == "1"
    for asset in ("journal.js", "losses/", "losses/losses.js", "losses/losses.css"):
        assert client.get(ROOT + asset).status_code == 200
    assert client.post(ROOT + "api/login", headers={"X-Returns": "1"}, json=LOGIN).status_code == 204
    assert client.get(API + "doc/2").status_code == 404
    assert "B学校" not in str(client.get(API + "list").json)
    headers = {"Authorization": "Bearer " + stock.rotate_key(db, "A")}
    evidence = b"\x89PNG\r\n\x1a\n-test"
    note = dict(
        school="A",
        seq=2,
        kind="审核通过",
        id="a-1",
        operator="审核员",
        result="现场核对",
        at=NOW.isoformat(),
        files=[dict(name="现场.png", base64=base64.b64encode(evidence).decode())],
    )
    assert client.post(API + "note", json=note).status_code == 401
    assert client.post(API + "note", json={**note, "school": "B"}, headers=headers).status_code == 401
    assert client.post(API + "note", json=note, headers=headers).json["added"] == 1
    assert client.post(API + "note", json=note, headers=headers).json["added"] == 0
    assert client.post(API + "note", json={**note, "result": "覆盖"}, headers=headers).status_code == 400
    assert client.get(API + "doc/1").json["reviewer"] == "审核员"
    assert client.get(API + "doc/1/proof/1?preview=1").data == evidence
    assert client.get(API + "doc/2/proof/1").status_code == 404
    assert client.get(ROOT + "api/counts/doc/1/proof/1").status_code == 404
    losses.grant(db, USER, "B", {"查看"})
    assert client.get(API + "export").status_code == 403
    assert client.get(API + "list").json["summary"]["amount"] is None
    obj = client.get(API + "doc/2").json
    assert "rate" not in obj["lines"][0] and "88.83" not in str(obj)
    losses.grant(db, USER, "B", {"查看", "导出"})
    exported = client.get(API + "export").data.decode("utf-8-sig")
    assert "损耗金额" not in exported and "第二校用户" in exported and "88.83" not in exported
    rows = list(csv.DictReader(io.StringIO(client.get(API + "export?school=A").data.decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["说明"] == "'=formula()" and rows[0]["损耗金额（元）"] == "4.50"
    losses.grant(db, USER, "A", {"查看"})
    assert "files" not in client.get(API + "doc/1").json
    assert client.get(API + "doc/1/proof/1?preview=1").status_code == 404
    losses.grant(db, USER, "A", set())
    assert client.get(API + "doc/1").status_code == 404
    assert client.get(API + "list?start=2026-04-02&end=2026-04-01").status_code == 400


def test_multiline_drill_and_export_only_matching_rows(db):
    push(
        db,
        event(1, "入库", 100),
        event(2, "入库", 100, lot="L2", code="F2", food="面粉", category="粮油", unit="袋"),
        event(3, qty=1, ref="L-3", loss_reason="意外损坏"),
        event(4, qty=6, ref="L-3", lot="L2", code="F2", loss_reason="过期变质"),
    )
    result = report.report(db, USER, {"view": "alerts"}, now=NOW)
    assert result["total"] == 1 and result["rows"][0]["count"] == 1
    assert result["rows"][0]["amount"] == "27.00"
    assert report.detail(db, USER, 1)["amount"] == "31.50"
    assert (
        report.report(db, USER, {"category": "粮油", "reason": "过期变质", "view": "foods"})["rows"][0]["qty"]
        == "6"
    )
    rows = list(csv.DictReader(io.StringIO(report.export(db, USER, {"view": "alerts"}).decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["入库单号"] == "D-2" and rows[0]["食材名称"] == "面粉"
    with pytest.raises(ValueError):
        push(db, event(5, receipt_seq=2))
    assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 4
