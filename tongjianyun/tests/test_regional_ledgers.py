"""Source projections, negative access checks and disposable native registration flow."""

import base64
import io
from datetime import date
from unittest.mock import patch

import frappe
import pytest
from PIL import Image

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    regional_ledgers as api,
    school_ledgers as school,
    ledger_sources as sources,
    directory,
)

D = frappe._dict


def jpg(color):
    out = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(out, "JPEG")
    return out.getvalue()


def test_daily_obligations_exclude_suspended_future_and_ungranted_data():
    now = date(2026, 12, 20)
    q = D(start=date(2026, 12, 18), end=now, site="")
    site = D(name="C", company="A", service_mode="自营")
    week = D(name="W", company="A", custom_tjy_canteen="C")
    rows = {
        c.WEEK: [week],
        school.DT: [
            D(
                company="A",
                canteen="C",
                name="x",
                service_date="2026-12-18",
                kind="餐厨废弃物处理",
                details='{"reason":"未产生","entries":[]}',
                no_activity=1,
                reported_at=now,
            )
        ],
    }
    plan = {
        "2026-12-18": ["午餐"],
        "2026-12-19": [],
        "2026-12-20": ["早餐", "午餐"],
        "2026-12-21": ["早餐"],
    }
    called = []

    def read(dt, filters, fields):
        called.append(dt)
        return rows.get(dt, [])

    with (
        patch.object(api.board, "_rows", side_effect=read),
        patch.object(frappe.db, "get_value", return_value=date(2026, 12, 1)),
        patch.object(frappe, "get_doc", return_value=week),
        patch.object(
            sources.meal_adjustments, "_effective_meals_from_doc", return_value=[]
        ),
        patch.object(sources.weekly_menu_checks, "_expected", return_value=plan),
        patch.object(sources.meal_ledger, "_week_proof", return_value={}),
    ):
        result, _ = sources.collect(
            q, {"A": dict(rights={"ledgers"})}, {"C": (site, {})}, now
        )
    stats = api.summary(result)
    assert (stats["due"], stats["done"], stats["missing"], stats["pending"]) == (
        15,
        1,
        6,
        8,
    )
    assert stats["rate"] == 6.7 and api.summary([])["rate"] is None
    assert "迟填" in next(r for r in result if r["filled"])["flags"]
    assert not set(called).intersection(
        (
            c.COMPANION,
            c.RECEIVING,
            c.TRAINING,
            "Tongjianyun Worker Check",
            "Tongjianyun Video Alarm",
            "Purchase Order",
        )
    )
    assert all(not r["exportable"] for r in result)


def test_ledger_roles_and_queries():
    with patch.object(api, "_scope", return_value={"school": dict(area="district")}):
        with pytest.raises(frappe.PermissionError):
            api._query(dict(company="outside"), date.today())
    with patch.object(
        api,
        "_load",
        return_value=(
            D(kind="", status="", search=""),
            {},
            {},
            [dict(exportable=False)],
            [],
        ),
    ):
        with pytest.raises(frappe.PermissionError):
            api.download({})
    assert (
        "ledger_export" in directory.ACTIONS
        and "ledger_export" not in directory.INSPECTION_RIGHTS
    )
    assert not api._actions(
        {"accountable": False, "flags": ["异常"]}, {"ledger_assign"}, None
    )
    assert school.digest("A", "C", "2026-12-20", "清洗消毒") != school.digest(
        "B", "C", "2026-12-20", "清洗消毒"
    )
    assert school.content("废油脂处理", [], True, "未产生")["reason"] == "未产生"
    with pytest.raises(frappe.ValidationError):
        school.content("清洗消毒", [], True, "未产生")
    with pytest.raises(frappe.ValidationError):
        school.content(
            "食品添加剂使用", [["12:00", "A", "1", "B", "-1", "C"]], False, ""
        )


def test_native_ledger_and_independent_review():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Disposable installation only")
    frappe.db.savepoint("ledger_test")
    try:
        site = frappe.db.get_value(
            c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        q = dict(
            company=site.company,
            site=site.name,
            start=api.today(),
            end=api.today(),
            kind="清洗消毒",
        )
        info = dict(
            id=site.company,
            title="学校",
            area="A",
            rights=set(directory.ACTIONS),
            sites={},
        )
        with patch.object(api, "_scope", return_value={site.company: info}):
            item = dict(
                entries=[["00:00", "餐具", "蒸汽", "测试", "异常", "甲"]],
                exception="需重新清洗",
            )
            args = (site.name, api.today(), "清洗消毒", item)
            name = school.save(*args, picture=base64.b64encode(jpg("green")).decode())
            with pytest.raises(frappe.ValidationError):
                school.save(*args)
            assert school.dashboard(site.name)["rows"]["清洗消毒"]["id"] == name
            result = api.dashboard(q)
            r = next(r for r in result["rows"] if r["number"] == name)
            assert "photo" not in r and "version" not in r
            uid = r["id"]
            d = api.detail(q, uid)
            assert d["actions"] == ["下发整改"]
            assert api.image(q, uid, d["version"], "台账")
            assert name in api.download(q)
            info["rights"].remove("ledger_media")
            with pytest.raises(frappe.PermissionError):
                api.image(q, uid, d["version"], "台账")
            info["rights"].add("ledger_media")
            with patch.object(
                api.cases,
                "candidates",
                return_value=[dict(value=frappe.session.user, label="测试")],
            ):
                task = api.act(
                    q,
                    uid,
                    d["version"],
                    "下发整改",
                    "复查",
                    frappe.session.user,
                    api.today(),
                )
            f = frappe.get_doc(c.FINDING, task)
            assert f.finding_key == "TJL-" + uid
            proof = api.alarm_input.save_file(
                "ledger-test.jpg",
                jpg("purple"),
                c.FINDING,
                task,
                is_private=1,
                df="evidence",
            )
            f.reload()
            f.evidence = proof.file_url
            f.rectification = "已处理"
            f.save()
            assert api.cases.submit(f, "提交整改") == "待复核"
            current = api.detail(q, uid)
            with pytest.raises(frappe.PermissionError):
                api.act(q, uid, current["version"], "通过", "本人审核")
            owner = frappe.session.user
            try:
                frappe.set_user("canteen-reader@example.com")
                assert api.act(q, uid, current["version"], "通过", "已复核") == task
            finally:
                frappe.set_user(owner)
            assert api.detail(q, uid)["progress"] == "已销项"
    finally:
        frappe.db.rollback(save_point="ledger_test")
