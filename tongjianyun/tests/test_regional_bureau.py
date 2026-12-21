"""Safety report tests. Production snapshots are never created by this suite."""

import base64
import io
from datetime import date
from unittest.mock import patch
from zipfile import ZipFile

import frappe
import pytest
from openpyxl import load_workbook
from PIL import Image

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    bureau_sources as src,
    bureau_export as out,
    directory,
    regional_bureau as api,
    school_ledgers as school,
)


def test_deduplicated_meal_and_complete_periods():
    r = dict(duty="lunch", required=True, filled=True, flags=[], status="已填")
    d = src.stats(
        [r, r, dict(r, duty="dinner", filled=False, status="缺报", flags=["缺报"])]
    )
    assert (d["due"], d["filled"], d["missing"], d["rate"]) == (2, 1, 1, 50)
    assert src.stats([])["rate"] is None
    q = frappe._dict(
        start=date(2026, 12, 14), end=date(2026, 12, 20), now=date(2026, 12, 21)
    )
    day = dict(kind="日管控", required=True, company="A", site="C", date="2026-12-15")
    assert list(src.period_slots([day], q).values()) == [False]
    week = dict(day, kind="周排查", required=False)
    assert (
        list(src.period_slots([day, week], q).values()) == [True] and week["required"]
    )
    q.end = date(2026, 12, 19)
    assert not src.period_slots([day], q)
    q.end = q.now = date(2026, 12, 20)
    assert not src.period_slots([day], q)
    q.update(start=date(2026, 12, 1), end=date(2026, 12, 31), now=date(2027, 1, 1))
    assert {k[2] for k in src.period_slots([day], q)} == {"weekly", "monthly"}


def test_additive_reference_is_scoped_and_only_a_reminder():
    def row(n, site="X"):
        return dict(
            kind="additives",
            filled=True,
            values=["", "A", "", "菜", str(n)],
            flags=[],
            company="A",
            site=site,
        )

    rows = [row(1), row(2), row(5), row(100, "Y")]
    src._compare_additives(rows)
    assert [bool(r["flags"]) for r in rows] == [False, False, True, False]


def test_bureau_output_preserves_text_and_protects_cells():
    s = dict(id="A", title="示例", sites={"C": "食堂"})
    r = src._missing(
        s,
        "C",
        "checks",
        "2026-12-11",
        "X",
        ["=1+2", "<script>", "午检", "", "", ""],
        "缺报",
    )
    data = dict(
        company="A",
        school="示例",
        start=r["date"],
        end=r["date"],
        label="测试",
        kind="checks",
        rows=[r],
    )
    html = out.printable(data)
    assert "签字" in html and "&lt;script&gt;" in html and "<script>" not in html
    sheet = load_workbook(io.BytesIO(out.xlsx(data))).active
    assert sheet["C5"].data_type == "s" and sheet["C5"].value == "=1+2"
    ext, raw = out.pack([data, dict(data, school="../B")], "xlsx")
    assert ext == "zip"
    with ZipFile(io.BytesIO(raw)) as z:
        assert len(z.namelist()) == 2 and not any("/" in n for n in z.namelist())


def test_rights_for_staff_and_evidence_are_not_inherited_from_other_schools():
    a = dict(
        rights={"bureau", "ledgers", "ledger_media", "ledger_export"},
        id="A",
        title="A",
        area="北",
        sites={},
    )
    b = dict(a, id="B", rights={"workers", "ledgers"})
    assert not src.requires(a, "checks") and not src.requires(b, "training")
    assert not api._can_output(a) and not api._can_media(a)
    with patch.object(api.regional_ledgers, "_scope", return_value={"A": a, "B": b}):
        for params in [
            dict(company="B"),
            dict(company="A", view="checks"),
            dict(view="archives", kind="training"),
        ]:
            with pytest.raises(frappe.PermissionError):
                api.dashboard(params)
        with pytest.raises(frappe.ValidationError):
            api.dashboard(dict(start="2022-01-01", end="2024-01-01"))
        with pytest.raises(frappe.PermissionError):
            api.history(dict(view="archives"), "unknown")


def test_real_ledger_read_media_and_archive_lifecycle():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Disposable installation only")
    frappe.db.savepoint("bureau_test")
    try:
        site = frappe.db.get_value(
            c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        info = dict(
            id=site.company,
            title="示例学校",
            area="A",
            rights=set(directory.ACTIONS),
            sites={},
        )
        q = dict(
            company=site.company,
            site=site.name,
            start=api.today(),
            end=api.today(),
            view="clean",
        )
        with patch.object(
            api.regional_ledgers, "_scope", return_value={site.company: info}
        ):
            image = io.BytesIO()
            Image.new("RGB", (40, 40), "green").save(image, "JPEG")
            payload = dict(
                entries=[["00:00", "餐具", "蒸汽", "测试", "异常", "甲"]],
                exception="需复查",
            )
            args = (site.name, api.today(), "清洗消毒", payload)
            name = school.save(
                *args, picture=base64.b64encode(image.getvalue()).decode()
            )
            report = api.dashboard(q)
            row = next(r for r in report["rows"] if r["source"] == name)
            assert "消毒检查异常" in row["flags"] and "photo" not in row
            obj = api.detail(q, row["id"])
            assert api.media(q, row["id"], obj["version"], "报表")["content"]
            info["rights"].discard("bureau_media")
            with pytest.raises(frappe.PermissionError):
                api.media(q, row["id"], obj["version"], "报表")
            fingerprint = report["fingerprint"]
            with pytest.raises(frappe.ValidationError):
                api.archive(dict(q, search="餐具"), fingerprint)
            a = api.archive(q, fingerprint)
            assert a["revision"] == 1
            with pytest.raises(frappe.ValidationError):
                api.archive(q, fingerprint)
            payload.update(change="订正", exception="复查完成")
            school.save(*args, version=obj["row"]["modified"])
            with pytest.raises(frappe.ValidationError):
                api.archive(q, fingerprint)
            assert api.archive(q, api.dashboard(q)["fingerprint"])["revision"] == 2
            hist = dict(q, view="archives", kind="clean")
            assert api.dashboard(hist)["total"] == 2
            assert api.history(hist, a["id"])["rows"][0]["values"][-1] == "需复查"
            assert "需复查" in api.download(hist, "print", a["id"])["html"]
            info["rights"].remove("bureau_export")
            with pytest.raises(frappe.PermissionError):
                api.download(hist, "xlsx", a["id"])
            info["rights"].remove("bureau")
            with pytest.raises(frappe.PermissionError):
                api.history(hist, a["id"])
    finally:
        frappe.db.rollback(save_point="bureau_test")


def test_every_form_has_matching_columns_and_pending_shifts_are_not_late():
    from datetime import datetime
    import json

    now = datetime(2026, 12, 21, 10)
    row = frappe._dict(
        name="original",
        period="晨检",
        employee="worker",
        company="A",
        meal_type="午餐",
        external_dish="青菜",
        weight=150,
        photo="yes",
        topic="食安",
        result="合格",
    )
    lookup = (
        {("A", "worker"): frappe._dict(employee_name="甲", designation="后厨")},
        {},
        {},
        {"original": [frappe._dict(idx=1, control="洗消", result="正常")]},
    )
    for k in src.TITLES:
        if k in src.FORMS:
            row.kind = src.FORMS[k]
            values = ["00:00", "类别", "1", "菜", "1", "甲"]
            row.details = json.dumps(dict(entries=[values]))
        values, flags = next(src._lines(k, row, lookup, now))
        assert len(values) == len(src.HEADERS[k])
        assert not flags
    s = dict(id="A", title="学校", sites={"C": "食堂"})
    pending = src._missing(
        s, "C", "checks", now.date(), "test", ["甲", "", "午检", "", "", ""], "排班待检"
    )
    result = src.stats([pending])
    assert result["pending"] == 1 and result["missing"] == result["alerts"] == 0


def test_directory_does_not_implicitly_upgrade_old_ledger_grants():
    grant = frappe._dict(
        assigned_role="监管检查员",
        jurisdiction="",
        actions="read,ledgers,workers,ledger_media,ledger_export",
    )
    assert "bureau" not in directory._rights("监管检查员", grant, {})
    grant.actions += ",bureau,bureau_media,bureau_export,bureau_archive"
    granted = set(directory._rights("监管检查员", grant, {}))
    assert {"bureau", "bureau_media"} <= granted
    assert not granted.intersection({"bureau_export", "bureau_archive"})
