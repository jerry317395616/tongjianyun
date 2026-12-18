"""Offline tests for regional physical-count supervision."""

import base64
import csv
import io
from contextlib import closing
from datetime import datetime

import pytest
from werkzeug.test import Client

from tongjianyun.tongjianyun_supervision.returns_plugin import (
    counts,
    count_report as report,
    inventory,
    store,
)
from tongjianyun.tongjianyun_supervision.returns_plugin.web import App, ROOT

API = ROOT + "api/counts/"
USER = "counter"
PASSWORD = "local-count-fixture"
NOW = datetime(2026, 4, 30, 8, tzinfo=inventory.UTC)
DAY = "2026-04-06"
MONTH = {"start": "2026-04-01", "end": "2026-04-30"}


def event(seq, kind="盘点", qty="8", **fields):
    row = dict(
        seq=seq,
        id=f"e{seq}",
        at=f"{DAY}T08:00:00+08:00",
        kind=kind,
        ref="PD-101",
        code="R01",
        lot="1",
        canteen="一食堂",
        warehouse="原料库",
        operator="王老师",
    )
    if kind == "入库":
        row.update(food="大米", unit="kg", expiry="2026-06-30", rate="5.50")
    if qty is not None:
        row["qty"] = qty
    return {**row, **fields}


def push(db, *rows, school="A"):
    return inventory.sync(
        db,
        dict(school=school, as_of=NOW.isoformat(), through=rows[-1]["seq"] if rows else 0, events=list(rows)),
        now=NOW,
    )


def note(**kwargs):
    return dict(
        dict(
            id="review-1",
            school="A",
            seq=2,
            operator="复核员",
            at=DAY + "T12:00:00+08:00",
            kind="复核通过",
            result="核对原单",
        ),
        **kwargs,
    )


@pytest.fixture
def db(tmp_path):
    home = tmp_path / "data"
    store.initialize(home)
    with closing(store.connect(home)) as db:
        store.account(db, USER, PASSWORD)
        for key in "ABC":
            inventory.register(db, key, key + "学校")
        counts.grant(db, USER, "A", counts.PERMISSIONS)
        yield db


def test_original_values_and_later_recounts_are_separate(db):
    rows = [
        event(1, "入库", 10),
        event(2, spec="一级", reason="散装损耗"),
        event(3, "入库", 3, lot="2"),
        event(4, qty="4", lot="2", count_complete=True),
    ]
    push(db, *rows)
    assert push(db, *rows)["added"] == 0
    one = report.detail(db, USER, 1)
    assert one["gain"] == "5.50" and one["loss"] == "11.00" and one["count"] == 2
    assert one["pending"] == 2 and one["complete"] and one["lines"][0]["reason"] == "散装损耗"
    push(
        db,
        event(5, "核价", None, rate=22),
        event(6, "出库", 1),
        event(7, "盘点调整", None, ref="TZ-01"),
        event(8, qty=8),
        event(9, qty=7),
    )
    origin = report.detail(db, USER, 1)
    assert origin["gain"] == "5.50" and origin["loss"] == "11.00"
    first = origin["lines"][0]
    assert (first["rate"], first["book"], first["actual"], first["diff"]) == ("5.5", "10", "8", "-2")
    assert first["next_ref"] == "TZ-01" and first["next_delta"] == "-2" and first["status"] == "已调整"
    assert report.detail(db, USER, 2)["lines"][0]["status"] == "已复盘"
    assert report.detail(db, USER, 3)["round"] == 3
    result = report.report(db, USER, dict(MONTH, view="analysis"), now=NOW)
    assert result["rows"][0]["positive"] == "2" and result["rows"][0]["negative"] == "2"
    assert result["counts"]["history"] == 3


def test_migration_never_invents_old_price_and_is_idempotent(db, tmp_path):
    push(db, event(1, "入库", 10), event(2), event(3, "核价", None, rate="25"))
    with db:
        db.execute("DELETE FROM count_lines")
        db.execute("DELETE FROM count_docs")
    store.initialize(tmp_path / "data")
    store.initialize(tmp_path / "data")
    doc = report.report(db, USER, {"view": "history"}, now=NOW)["rows"][0]
    assert doc["legacy"] and doc["loss"] is None
    row = report.detail(db, USER, doc["id"])["lines"][0]
    assert row["rate"] is None and row["book"] == "10" and row["actual"] == "8"
    assert db.execute("SELECT count(*) FROM count_lines").fetchone()[0] == 1


def test_plans_due_overdue_missing_and_paused(db):
    for key in "ABC":
        counts.grant(db, USER, key, counts.PERMISSIONS)
        counts.set_plan(db, key, "2026-04-01", "每月")
    push(db, event(1, "入库", 10), event(2, count_complete=True))
    push(db, school="B")
    summary = report.report(db, USER, MONTH, now=NOW)["summary"]
    assert summary["scheduled"] == 3 and summary["done"] == 1 and summary["unknown"] == 1
    assert summary["remaining"] == 1 and summary["percent"] is None
    counts.set_plan(db, "B", "2026-05-01", "暂停")
    later = datetime(2026, 5, 3, tzinfo=inventory.UTC)
    inventory.sync(db, dict(school="B", as_of=later.isoformat(), through=0, events=[]), now=later)
    result = report.report(db, USER, {"view": "alerts"}, now=later)
    assert any(r["reason"] == "逾期未盘点" and r["school"] == "B" for r in result["rows"])
    previous = report.report(db, USER, dict(MONTH, view="alerts"), now=later)
    assert any(r["reason"] == "逾期未盘点" and r["school"] == "B" for r in previous["rows"])
    assert not any(r["school"] == "C" for r in result["rows"])
    with pytest.raises(ValueError):
        counts.set_plan(db, "B", "2026-04-01", "每周")
    with pytest.raises(ValueError):
        counts.set_plan(db, "C", "2026-05-02", "每月")


def test_weekly_quarterly_and_threshold(db):
    counts.set_plan(db, "A", "2026-04-06", "每周", "25")
    push(db, event(1, "入库", 10), event(2, count_complete=True))
    result = report.report(db, USER, dict(MONTH), now=NOW)
    assert result["rows"][0]["scheduled"] == 4 and result["rows"][0]["done"] == 1
    assert result["rows"][0]["state"] == "已逾期" and result["summary"]["percent"] == 0
    assert report.detail(db, USER, 1)["large"] == 0
    counts.set_plan(db, "A", "2026-07-01", "每季度")
    assert report.detail(db, USER, 1)["threshold"] == "25"
    assert (
        report.report(db, USER, dict(start="2026-07-01"), now=datetime(2026, 9, 1, tzinfo=inventory.UTC))[
            "rows"
        ][0]["scheduled"]
        == 1
    )


def test_separate_grants_and_safe_downloads(db, tmp_path):
    push(db, event(1, "入库", 10), event(2, reason="=bad()"))
    push(db, event(1, "入库", 10, rate=112), event(2, operator="B经办"), school="B")
    inventory.grant(db, USER, "B", inventory.GRANTS)
    store.grant(db, USER, "B", store.PERMISSIONS)
    raw = note(files=[dict(name="凭证.pdf", base64=base64.b64encode(b"%PDF-fixture").decode())])
    counts.append_note(db, raw)
    assert counts.append_note(db, raw)["added"] == 0
    with pytest.raises(ValueError):
        counts.append_note(db, note(result="篡改"))
    client = Client(App(tmp_path / "data"))
    assert client.get(API + "list").status_code == 401
    assert (
        client.post(
            ROOT + "api/login", headers={"X-Returns": "1"}, json=dict(login=USER, password=PASSWORD)
        ).status_code
        == 204
    )
    assert client.head(ROOT).headers["X-TJY-Counts"] == "1"
    assert client.get(API + "doc/2").status_code == 404
    assert client.get(API + "doc/1/proof/1").data == b"%PDF-fixture"
    assert "B学校" not in str(client.get(API + "list?view=history").json)
    counts.grant(db, USER, "B", {"查看"})
    assert client.get(API + "doc/2/proof/1").status_code == 404
    assert "rate" not in client.get(API + "doc/2").json["lines"][0]
    assert client.get(API + "list").json["summary"]["loss"] is None
    assert client.get(API + "export").status_code == 403
    counts.grant(db, USER, "B", {"查看", "导出"})
    text = client.get(API + "export").data.decode("utf-8-sig")
    assert "单价" not in text and "112" not in text and "B经办" in text
    rows = list(csv.DictReader(io.StringIO(client.get(API + "export?school=A").data.decode("utf-8-sig"))))
    assert rows[0]["原因"] == "'=bad()" and rows[0]["盘亏（元）"] == "11.00"
    counts.grant(db, USER, "A", {"查看"})
    assert "files" not in client.get(API + "doc/1").json
    assert client.get(API + "doc/1/proof/1").status_code == 404
    counts.grant(db, USER, "A", set())
    assert client.get(API + "doc/1").status_code == 404
    assert client.get(API + "list?start=2026-04-30&end=2026-04-01").status_code == 400


def test_notes_from_school_key_and_rollback(db, tmp_path):
    client = Client(App(tmp_path / "data"))
    key = inventory.rotate_key(db, "A")
    headers = {"Authorization": "Bearer " + key}
    push(db, event(1, "入库", 10), event(2))
    assert client.post(API + "note", json=note()).status_code == 401
    assert client.post(API + "note", json=note(school="B"), headers=headers).status_code == 401
    assert client.post(API + "note", json=note(), headers=headers).json["added"] == 1
    assert client.post(API + "note", json=note(id="fix", kind="差异处理"), headers=headers).status_code == 200
    doc = report.detail(db, USER, 1)
    assert doc["reviewer"] == "复核员" and not doc["pending"]
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "10"
    with pytest.raises(ValueError):
        push(db, event(3, "出库", 3), event(4, count_complete="yes"))
    assert db.execute("SELECT qty FROM stock_lots").fetchone()[0] == "10"


def test_document_boundaries_search_and_paging(db):
    push(
        db,
        event(1, "入库", 12),
        event(2),
        event(3, "入库", 9, warehouse="厨房仓"),
        event(4, qty=7, warehouse="厨房仓", operator="其他经办"),
        *(event(i, qty=i, ref=f"PD-{i}") for i in range(5, 16)),
    )
    result = report.report(db, USER, {"view": "history", "page": "2", "size": "10"}, now=NOW)
    assert result["total"] == 13 and len(result["rows"]) == 3
    matched = report.report(db, USER, {"view": "history", "q": "其他经办", "warehouse": "厨房仓"}, now=NOW)
    assert matched["total"] == 1 and matched["rows"][0]["loss"] == "11.00"
    assert report.report(db, USER, {"q": "pd-101", "view": "history"}, now=NOW)["total"] == 2
    assert not report.report(db, USER, {"start": "2026-04-07", "view": "history"}, now=NOW)["total"]
    assert not report.report(db, USER, {"code": "R01", "unit": "盒", "view": "history"}, now=NOW)["total"]
    # The analysis drill-down only includes variances. PD-12 matches the 12 kg book balance.
    differences = report.report(db, USER, {"code": "R01", "unit": "kg", "view": "history"}, now=NOW)
    assert differences["total"] == 12 and "PD-12" not in {r["ref"] for r in differences["rows"]}
