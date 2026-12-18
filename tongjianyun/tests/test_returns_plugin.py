"""Offline checks for the independent regional returns ledger."""

import csv
import io
import json
from contextlib import closing

import pytest
from werkzeug.test import Client

from tongjianyun.tongjianyun_supervision.returns_plugin import store
from tongjianyun.tongjianyun_supervision.returns_plugin.web import ROOT, App

API = ROOT + "api/"
HEADERS = {"X-Returns": "1"}
LOGIN = {"login": "auditor", "password": "fixture-local-only"}
ALL = {"查看", "金额", "凭证", "导出"}


def document(number, kind="采购退货", **kwargs):
    doc = dict(
        number=number,
        kind=kind,
        state="已提交",
        day="2026-12-15",
        canteen="一食堂",
        warehouse="原料仓",
        supplier="蔬果供应商",
        reason="实物与订单不符",
        operator="验收员",
        purchase="PO-01",
        receipt="PR-01",
        acceptance="YS-01",
        lines=[
            dict(food="白菜", spec="有机", qty="1.005", rate="3", unit="kg", lot="LOT-9", source_line="1")
        ],
    )
    if kind == "领料退库":
        doc.update(issue="LL-002", supplier="", receipt="", purchase="", acceptance="")
    if kind == "验收拒收":
        doc.update(warehouse="", receipt="")
    return {**doc, **kwargs}


def ingest(db, path, school, *docs):
    source = path / "import.json"
    data = dict(school=school, title=school + "学校", documents=list(docs))
    source.write_text(json.dumps(data), encoding="utf-8")
    return store.ingest(db, source)


@pytest.fixture
def state(tmp_path):
    home = tmp_path / "private"
    store.initialize(home)
    with closing(store.connect(home)) as db:
        (tmp_path / "证明.pdf").write_bytes(b"%PDF-1.5 TEST")
        ingest(
            db,
            tmp_path,
            "A",
            document("TH-01", proofs=["证明.pdf"]),
            document("TK-01", "领料退库"),
            document("JS-01", "验收拒收"),
            document("TH-02", state="草稿"),
            document("TH-03", state="已取消"),
        )
        ingest(db, tmp_path, "B", document("TH-01", supplier="第二校供应商", proofs=["证明.pdf"]))
        store.account(db, LOGIN["login"], LOGIN["password"])
        store.grant(db, LOGIN["login"], "A", ALL)
        client = Client(App(home))
        login = client.post(API + "login", headers=HEADERS, json=LOGIN)
        assert login.status_code == 204
        assert "Secure" in login.headers["Set-Cookie"] and "HttpOnly" in login.headers["Set-Cookie"]
        yield db, client


def test_ledger_counts_original_references_and_evidence(state):
    db, client = state
    result = client.get(API + "list").json
    assert result["total"] == 5
    assert result["counts"] == {"采购退货": 3, "领料退库": 1, "验收拒收": 1}
    assert result["summary"] == {
        "count": 2,
        "schools": 1,
        "suppliers": 1,
        "amount": "6.04",
        "money": 1,
        "pending": 0,
    }
    assert "第二校" not in str(result)
    row = client.get(API + "doc/1").json
    assert row["amount"] == "3.02"
    assert row["lines"][0]["source_line"] == "1"
    assert all(other["id"] in (3, 4, 5) for other in row["related"])
    assert len(row["related"]) == 3
    assert row["files"][0]["title"] == "证明.pdf"
    proof = client.get(API + "doc/1/proof/1")
    assert proof.data == b"%PDF-1.5 TEST"
    assert proof.headers["Content-Disposition"].startswith("attachment;")
    assert "no-store" in proof.headers["Cache-Control"]
    assert client.get(API + "doc/2/proof/1").status_code == 404
    rejected = client.get(API + "list", query_string={"kind": "验收拒收"}).json
    assert rejected["total"] == 1 and rejected["summary"]["count"] == 0
    assert rejected["counts"] == result["counts"]


def test_cross_school_grants_are_live_and_fail_closed(state):
    db, client = state
    assert client.get(API + "doc/6").status_code == client.get(API + "doc/98765").status_code == 404
    assert client.get(API + "doc/6/proof/2").status_code == 404
    assert client.get(API + "list?school=B").json["total"] == 0
    assert client.get(API + "export?school=B").status_code == 403
    store.grant(db, "auditor", "B", {"查看"})
    data = client.get(API + "list").json
    assert data["summary"]["amount"] is None and data["summary"]["schools"] == 2
    assert data["summary"]["pending"] is None
    assert not data["exportable"]
    assert client.get(API + "export").status_code == 403
    hidden = client.get(API + "doc/6").json
    assert hidden["amount"] is None and "files" not in hidden
    assert {"amount", "rate", "cents"}.isdisjoint(hidden["lines"][0])
    assert client.get(API + "doc/6/proof/2").status_code == 404
    store.grant(db, "auditor", "B", {"查看", "导出"})
    exported = client.get(API + "export").data.decode("utf-8-sig")
    assert "第二校供应商" in exported and "单价" not in exported and "3.02" not in exported
    assert "单价" in client.get(API + "export?school=A").data.decode("utf-8-sig")
    store.grant(db, "auditor", "A", set())
    assert client.get(API + "doc/1").status_code == 404
    assert client.get(API + "doc/1/proof/1").status_code == 404
    assert client.get(API + "list").json["total"] == 1
    with pytest.raises(ValueError):
        store.grant(db, "auditor", "A", {"导出"})


def test_scoped_search_missing_price_paging_and_csv(state, tmp_path):
    db, client = state
    new = document(
        "TH-04", day="2026-12-17", supplier="=formula()", lines=[dict(food="米", qty=2, unit="袋")]
    )
    ingest(db, tmp_path, "A", new, *(document(f"extra-{i}") for i in range(10)))
    data = client.get(API + "list?size=10&page=2").json
    assert data["total"] == 16 and len(data["rows"]) == 6
    assert data["summary"]["pending"] == 1 and data["summary"]["amount"] is None
    assert client.get(API + "list?start=2026-12-18&end=2026-12-15").status_code == 400
    assert client.get(API + "list?size=0").status_code == 400
    assert client.get(API + "list?q=LOT-9").json["total"] == 15
    assert client.get(API + "list?q=LL-002").json["total"] == 1
    assert client.get(API + "list?q=PR-01").json["total"] == 14
    assert client.get(API + "list?q=%25").json["total"] == 0
    args = {
        "q": "米",
        "state": "已提交",
        "warehouse": "原料仓",
        "canteen": "一食堂",
        "supplier": "=formula()",
        "school": "A",
        "kind": "采购退货",
        "start": "2026-12-17",
        "end": "2026-12-17",
    }
    assert client.get(API + "list", query_string=args).json["total"] == 1
    result = client.get(API + "export", query_string=args).data.decode("utf-8-sig")
    lines = list(csv.DictReader(io.StringIO(result)))
    assert len(lines) == 1 and lines[0]["供应商"] == "'=formula()" and lines[0]["行金额（元）"] == ""


def test_ingest_is_atomic_and_revisioned(state, tmp_path):
    db, client = state
    doc = document("TH-01", proofs=["证明.pdf"])
    assert ingest(db, tmp_path, "A", doc) == 0
    with pytest.raises(ValueError):
        ingest(db, tmp_path, "A", document("other"), {**doc, "state": "已取消"})
    assert client.get(API + "list").json["total"] == 5
    assert ingest(db, tmp_path, "A", {**doc, "state": "已取消", "revision": 2, "proofs": []}) == 1
    assert client.get(API + "doc/1").json["state"] == "已取消"
    assert client.get(API + "list").json["summary"]["amount"] == "3.02"
    assert client.get(API + "doc/1/proof/1").status_code == 404
    for change in (
        {"receipt": ""},
        {"kind": "其它"},
        {"proofs": ["../证明.pdf"]},
        {"lines": []},
        {"lines": [dict(food="米", qty="-2", unit="袋")]},
        {"currency": "USD"},
    ):
        with pytest.raises(ValueError):
            ingest(db, tmp_path, "A", document("bad", **change))


def test_original_snapshots_are_scoped_and_projected(state, tmp_path):
    db, client = state
    source = dict(
        school="A",
        number="PR-01",
        day="2026-12-14",
        operator="原单经办",
        lines=[dict(food="白菜", qty="10", unit="kg", rate="99.88", source_line="1")],
    )
    for change in ({"school": "B"}, {"number": "PR-other"}):
        with pytest.raises(ValueError):
            ingest(db, tmp_path, "A", document("TH-new", sources={"receipt": {**source, **change}}))
    with pytest.raises(ValueError):
        ingest(db, tmp_path, "A", document("TH-new", school="B"))
    ingest(db, tmp_path, "A", document("TH-01", revision=2, sources={"receipt": source}))
    store.grant(db, "auditor", "A", {"查看"})
    record = client.get(API + "doc/1").json
    assert record["sources"]["receipt"]["lines"][0]["qty"] == "10"
    assert "99.88" not in str(record)
    ingest(db, tmp_path, "A", document("TH-01", revision=3))
    assert client.get(API + "doc/1").json["sources"] == {}


def test_login_logout_and_private_storage(state):
    db, client = state
    assert client.head(ROOT).headers["X-TJY-Plugin"] == "regional-returns"
    assert client.get(ROOT).status_code == 200
    assert client.get(ROOT + "returns.sqlite3").status_code == 404
    assert client.post(API + "logout").status_code == 400
    assert client.post(API + "logout", headers=HEADERS).status_code == 204
    for path in ("list", "doc/1", "doc/1/proof/1", "export"):
        assert client.get(API + path, headers={"X-User": "auditor"}).status_code == 401
    assert client.post(API + "login", headers=HEADERS, json={**LOGIN, "password": "wrong"}).status_code == 401
    assert client.post(API + "login", headers=HEADERS, json=LOGIN).status_code == 204
    store.account(db, "auditor", "new-local-fixture")
    assert client.get(API + "list").status_code == 401
