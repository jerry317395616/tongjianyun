"""Real database checks run only in a disposable Frappe site."""

import json
from datetime import timedelta
from unittest.mock import patch
import frappe
import pytest
from frappe.utils import now_datetime, getdate, today
from tongjianyun.tests.test_cockpit import kitchen as kitchen
from tongjianyun.tests.test_regional_complaints import _account
from tongjianyun.tongjianyun_cockpit import (
    access as ac,
    api,
    registry,
    devices,
    incidents,
    forms,
    population,
    publication,
    business,
)


def test_form_export_and_search(kitchen):
    _, site = kitchen
    assert set(ac.LEDGERS) <= forms.FIELDS.keys()
    data = dict(
        kind="食材库温湿度",
        day=today(),
        title="上午巡查",
        person="周老师",
        attributes={"库房": "一号粮仓", "湿度百分比": "102", "温度℃": "17"},
    )
    with pytest.raises(frappe.ValidationError):
        registry.save(site, data)
    data["attributes"]["湿度百分比"] = "45"
    key = registry.save(site, data)
    rows = api.dashboard(site, "records", {"search": "一号粮仓"})["rows"]
    assert len(rows) == 1 and rows[0]["id"] == key
    assert "一号粮仓" in api.export(site)
    for (
        view
    ) in "home teams notices records trace meals environment devices alerts".split():
        assert "来源编号" in api.export(site, view=view)
    assert "一号粮仓" not in api.export(site, {"person": "其他人"})


def test_vendor_fields(kitchen):
    _, site = kitchen
    data = dict(
        kind="供应商补充资料",
        day=today(),
        title="配送证件",
        vendor="测试供应商",
        attributes={
            "档案类型": "送货人健康证",
            "送货人": "测试员",
            "健康证编号": "HS-1",
        },
    )
    with pytest.raises(frappe.ValidationError):
        registry.save(site, data)
    data.update(end=today())
    with pytest.raises(frappe.PermissionError):
        registry.save(site, data)
    with patch.object(business, "suppliers", return_value={"测试供应商": {}}):
        key = registry.save(site, data)
        d = frappe.get_doc(ac.ENTRY, key)
        assert registry.view(d)["attributes"]["健康证编号"] == "HS-1"
    assert not registry.public_rows(site)


def test_publication_revalidates(kitchen):
    co, site = kitchen
    reviewer = _account(co, "园务负责人")
    frappe.set_user("Administrator")
    item = dict(
        kind="反食品浪费登记",
        slot="午餐",
        day=today(),
        title="午餐表",
        amount="12",
        waste="2",
        person="内部人员",
    )
    key = registry.save(site, item)
    candidate = api.dashboard(site, "notices")["suggestions"][0]
    assert "内部人员" not in str(candidate)
    with pytest.raises(frappe.ValidationError):
        registry.save(site, dict(candidate, cleared=1, stamp="bad"))
    release = registry.save(site, dict(candidate, cleared=1))
    assert not registry.public_rows(site)
    registry.save(
        site,
        dict(item, waste="1"),
        key=key,
        version=str(frappe.db.get_value(ac.ENTRY, key, "modified")),
    )
    frappe.set_user(reviewer)
    with pytest.raises(frappe.ValidationError):
        registry.save(
            site,
            candidate,
            "公示",
            release,
            str(frappe.db.get_value(ac.ENTRY, release, "modified")),
        )
    assert not registry.public_rows(site)


def test_redacted_sources(kitchen):
    co, site = kitchen
    for dt, values in [
        (
            ac.c.CREDENTIAL,
            dict(
                docstatus=1,
                credential_type="从业人员健康证",
                subject_kind="从业人员",
                employee="private",
                from_date=today(),
                to_date=today(),
            ),
        ),
        (
            ac.c.COMPANION,
            dict(
                docstatus=1,
                meal_type="午餐",
                meal_date=today(),
                companion="private",
                attended_at=now_datetime(),
            ),
        ),
        (
            "Tongjianyun Safety Ledger",
            dict(
                kind="食品添加剂使用",
                service_date=today(),
                details=json.dumps(
                    {
                        "entries": [
                            ["10:00", "测试品", "batch", "测试菜", "2", "private"]
                        ]
                    }
                ),
            ),
        ),
    ]:
        d = frappe.get_doc(dict(doctype=dt, company=co, canteen=site, **values))
        d.name = frappe.generate_hash(length=10)
        d.db_insert()
    rows = api.dashboard(site, "notices")["suggestions"]
    assert {r["kind"] for r in rows} == {"陪餐公示", "健康合格证明", "食品添加剂使用"}
    assert "private" not in str(rows)
    for r in rows:
        registry.save(site, dict(r, cleared=1))
    assert not registry.public_rows(site)


def test_reference_age_and_incomplete(kitchen):
    day = getdate("2026-12-14")
    kids = [
        dict(date_of_birth="2020-12-14", gender="男"),
        dict(date_of_birth="2017-12-14", gender="Female"),
    ]
    school = population.targets(day, kids, "小学", None)
    assert school["values"]["energy"] == 1800 and school["total"] == 2
    assert (
        population.targets(day, kids[:1], "幼儿园", "全日制")["values"]["energy"]
        == 1280
    )
    assert not population.targets(day, kids, "幼儿园", None)["values"]
    assert not population.targets(day, kids + [{}], "小学", None)["values"]
    assert not population.targets(day, kids, None, None)["values"]
    with (
        patch.object(
            population.student_presence, "roster", return_value=({}, {"a": {}, "b": {}})
        ),
        patch.object(population.student_presence, "excluded", return_value={"a"}),
        patch.object(
            population.student_presence, "rows", return_value=[kids[0]]
        ) as rows,
    ):
        assert population.reference(ac.context(kitchen[1]), day)["excluded"] == 1
        assert rows.call_args.args[1]["name"][1] == ["b"]


def test_weight_matching_and_duplicate(kitchen):
    co, site = kitchen
    ctx = ac.context(site)
    q = ac.query(ctx, {})

    def row(ref, purpose, kg):
        return dict(
            reference=ref, purpose=purpose, kg=kg, slot="午餐", person="甲", day=today()
        )

    with patch.object(
        devices,
        "history",
        return_value=[
            row("a", "供餐", 10),
            row("a", "供餐", 5),
            row("a", "剩余", 0),
            row("b", "剩余", 2),
            row("c", "采购", 5),
        ],
    ):
        info = publication.summary(publication.waste_rows(ctx, q))
        assert info["ratio"] == 0 and info["supplied"] == 10 and info["pending"] == 1
        registry.save(
            site,
            dict(
                kind="反食品浪费登记",
                day=today(),
                title="复核",
                amount="10",
                waste="2",
                slot="午餐",
            ),
        )
        info = publication.summary(publication.waste_rows(ctx, q))
        assert info["ratio"] == 20 and info["supplied"] == 10
    assert (
        devices.measure(
            "智能电子秤",
            {},
            dict(kg=0, purpose="剩余", title="菜", slot="午餐", reference="x"),
        )[0]["kg"]
        == 0
    )
    with pytest.raises(frappe.ValidationError):
        devices.measure("智能电子秤", {}, dict(kg=1, purpose="供餐", title="菜"))


def test_transitions_and_resolution(kitchen, monkeypatch):
    co, site = kitchen
    gateway = _account(co, "食品安全员")
    monkeypatch.setitem(frappe.conf, "tjy_cockpit_gateway_user", gateway)
    d = devices.configure(
        site, dict(kind="食材库温湿度", title="一库", zone="食材仓库", ttl=30, max=30)
    )
    t = now_datetime()

    def send(i, temp):
        frappe.set_user(gateway)
        with patch.object(
            frappe,
            "get_request_header",
            side_effect={
                "Authorization": "token gateway",
                "X-Device-Key": d["token"],
            }.get,
        ):
            e = dict(
                at=str(t + timedelta(seconds=i)), event_id=str(i), temp=temp, rh=30
            )
            devices.ingest(d["id"], e)
            assert devices.ingest(d["id"], e)["duplicate"]
        frappe.set_user("Administrator")

    send(-80, 12)
    assert incidents.check_connections() == 1
    assert incidents.check_connections() == 0
    send(-10, 31)
    send(-8, 32)
    send(-5, 12)
    events = api.dashboard(
        site, "devices", dict(start=str((t - timedelta(days=1)).date()), end=today())
    )["events"]
    assert [e["event"] for e in events] == ["启用", "恢复正常", "告警", "离线", "上线"]
    r = next(e for e in events if e["event"] == "告警")
    with pytest.raises(frappe.ValidationError):
        incidents.handle(site, r["id"], r["version"], "办结", "已查")
    assert incidents.handle(site, r["id"], r["version"], "接单", "核实") == "处理中"
    with pytest.raises(frappe.ValidationError):
        incidents.handle(site, r["id"], r["version"], "办结", "重复")
    assert (
        incidents.handle(
            site,
            r["id"],
            str(frappe.db.get_value(ac.ENTRY, r["id"], "modified")),
            "办结",
            "复查正常",
        )
        == "已办结"
    )
    assert "复查正常" in api.export(
        site,
        dict(start=str((t - timedelta(days=1)).date()), end=today()),
        view="devices",
    )


def test_confirmed_counts_switch_to_frozen_day(kitchen):
    co, site = kitchen
    ctx = ac.context(site)
    day = getdate()
    w = frappe._dict(name="test-week", company=co, docstatus=1, kitchen_reconciled=0)
    d = frappe._dict(
        name="test-day",
        meal_date=day,
        docstatus=0,
        modified=now_datetime(),
        source_warehouse=ctx.site.raw_warehouse,
        kitchen_warehouse=ctx.site.kitchen_warehouse,
    )

    def rows(dt, filters, fields):
        if dt == ac.c.DAY:
            assert filters["company"] == co and filters["meal_week"] == w.name
            return [d]
        if dt == "Meal Kitchen Meal":
            assert filters["actual_confirmed"] == 1 and filters["parent"] == d.name
            return [frappe._dict(meal_type="午餐", actual_headcount=20)]
        return []

    with (
        patch.object(frappe, "get_doc", return_value=w),
        patch.object(business.board, "_menu_site", return_value=site),
        patch.object(business.board, "_rows", side_effect=rows),
        patch.object(business.meal_cost, "_meals", return_value=([], [])),
        patch.object(business.meal_cost, "_nutrition", return_value={}),
        patch.object(business.meal_cost, "_week", return_value=[]),
        patch.object(business.meal_ledger, "_week_proof", return_value={}),
        patch.object(
            business.meal_ledger,
            "_day_proof",
            return_value={
                "actual_meals": [dict(meal_type="午餐", actual_headcount=18)]
            },
        ) as proof,
    ):
        assert business._week(ctx, w, day, day)[1][0]["people"] == 20
        proof.assert_not_called()
        d.docstatus = 1
        final = business._week(ctx, w, day, day)[1]
        assert (
            len(final) == 1
            and final[0]["people"] == 18
            and final[0]["state"] == "已日结"
        )
        proof.return_value = None
        assert not business._week(ctx, w, day, day)[1]
        d.source_warehouse = "别的仓库"
        d.docstatus = 0
        assert not business._week(ctx, w, day, day)[1]


def test_scheduler_registration(kitchen):
    incidents.install_job()
    incidents.install_job()
    assert (
        frappe.db.count(
            "Scheduled Job Type", {"method": incidents.JOB, "cron_format": "* * * * *"}
        )
        == 1
    )
