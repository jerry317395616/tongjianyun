"""School isolation, notification cadence, combined rule authority and native review."""

from datetime import date, timedelta
import io
from unittest.mock import patch

import frappe
import pytest
from PIL import Image

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    regional_warnings as api,
    warning_engine as engine,
    warning_rules as rules,
    warning_sources,
)

D = frappe._dict
DAY = date(2026, 12, 21)


def test_warning_permissions_and_invalid_calendar():
    assert rules.permitted("expiry", {"warnings", "stock_detail"})
    assert not rules.permitted("expiry", {"warnings"})
    assert not rules.permitted("price", {"warnings", "orders"})
    assert not rules.permitted("price", {"orders", "meal_cost"})
    with patch.object(
        rules,
        "schools",
        return_value={"A": dict(area="东区", rights={"warnings"}, kinds={"health"})},
    ):
        for q in [
            dict(company="B"),
            dict(company="A", view="cycles"),
            dict(company="A", view="messages"),
            dict(mode="school", view="records"),
            dict(kind="alarm"),
        ]:
            with pytest.raises(frappe.PermissionError):
                api.dashboard(q)
        with pytest.raises(frappe.PermissionError):
            api.editor("A", "health")
    for args in (
        dict(first=7, second=8),
        dict(first=-3),
        dict(escalate=100),
        dict(users=["forged"]),
        dict(roles=["System Manager"]),
        dict(manager=False),
    ):
        with pytest.raises(frappe.ValidationError):
            rules.validate("health", dict({"manager": True}, **args), {})
    with pytest.raises(frappe.ValidationError):
        rules.validate("person", dict(manager=True, first=1), {})


def test_timing_delivered_once_and_escalation():
    cfg = dict(first=30, second=7, repeat=3, escalate=5)
    r = D(first_seen=DAY, due_on=DAY + timedelta(days=20))
    assert engine.phases(r, cfg, DAY, []) == ["首次"]
    prior = [D(outcome="已发送", stage="首次", sent_on=DAY)]
    assert not engine.phases(r, cfg, DAY, prior)
    assert engine.phases(r, cfg, DAY + timedelta(days=3), prior) == ["重复"]
    assert engine.phases(r, cfg, DAY + timedelta(days=13), prior) == ["二次", "升级"]
    s = dict(info={"X": D(manager="A")})
    users = {
        "a": dict(id="A", roles=["R"], sites={"X"}),
        "b": dict(id="B", roles=["R"], sites={"Y"}),
    }
    assert engine.recipients(
        s, "X", dict(users=["a", "b"], manager=True, roles=["R"]), users
    ) == {"A"}
    assert not engine.recipients(s, "X", dict(users=["a"], roles=[], manager=True), {})


def test_risk_score_and_cross_school_boundaries():
    rows = [
        dict(
            company="A",
            date=str(DAY),
            level="高",
            title="留样",
            site="C",
            kind="safety",
            status=state,
            late=state == "待整改",
        )
        for state in ("待整改", "待复核", "已销项")
    ]
    data = api.stats(rows, {"A": dict(title="甲校")})
    assert (
        data["active"] == 2
        and data["ranking"][0]["repeat"] == 1
        and data["ranking"][0]["score"] == 8
    )
    assert api.matches(rows[0], "逾期未结") and not api.matches(rows[2], "高风险未结")
    with (
        patch.object(
            engine, "records", return_value={"a": D(kind="device", closed_on=None)}
        ),
        patch.object(
            warning_sources, "collect", return_value=({}, ["未配置"], {"device"})
        ),
    ):
        assert not engine.combine({}, DAY, DAY, {}, {})[0]["a"].closed_on


def test_warning_pages_and_clean_install():
    for name in ("regional-warnings", "school-warnings"):
        page = frappe.get_doc("Page", name)
        page.load_assets()
        assert "预警接收配置" in page.script and "{% include" not in page.script
    for dt in (rules.EVENT, rules.RULE, rules.LOG):
        assert frappe.db.table_exists(dt)
        assert not any(p.write or p.create for p in frappe.get_meta(dt).permissions)
    if frappe.local.site == "tjy-demo.test":
        for view in api.VIEWS:
            result = api.dashboard(dict(view=view))
            assert result["filters"].view == view
            assert not any("业务依据暂不可核对" in n for n in result["notes"]), result[
                "notes"
            ]


def test_disposable_warning_registration_delivery_and_review():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Only the isolated CI site")
    frappe.db.savepoint("warnings_check")
    try:
        site = frappe.db.get_value(
            c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        co = site.company
        uid = rules.digest(co, site.name, "person", "test")
        now = api.getdate(api.today())
        s = dict(
            id=co,
            title="学校",
            area="辖区",
            rights=set(api.directory.ACTIONS),
            kinds={"person"},
        )
        event = dict(
            record_key=uid,
            company=co,
            canteen=site.name,
            kind="person",
            origin="test",
            summary="晨检异常",
            due_on=str(now),
            severity="高",
            finding_id="",
        )
        usr = "canteen-reader@example.com"
        actor = dict(id=usr, label="测试", roles=[rules.roles.DIRECTOR], sites=set())
        with (
            patch.object(rules, "schools", return_value={co: s}),
            patch.object(rules, "staff", return_value={"one": actor}),
            patch.object(
                warning_sources,
                "collect",
                side_effect=lambda *a: ({uid: dict(event)}, [], set()),
            ),
        ):
            rules.attach({co: s})
            payload = dict(
                kind="person",
                mode="自定义",
                settings=dict(users=["one"]),
                targets={co: ""},
                delegated=True,
            )
            with pytest.raises(frappe.PermissionError):
                api.configure(payload, mode="school")
            assert api.configure(payload) == 1
            with pytest.raises(frappe.ValidationError):
                api.configure(payload)
            assert api.editor(co, "person")["delegated"]
            engine.scan(s, now)
            engine.scan(s, now)
            assert frappe.db.count(rules.LOG, {"event_id": uid}) == 1
            message = frappe.db.get_value(
                rules.LOG, {"event_id": uid}, ["notification", "outcome"], as_dict=True
            )
            assert (
                message.outcome == "已发送"
                and frappe.db.get_value(
                    "Notification Log", message.notification, "for_user"
                )
                == usr
            )
            assert api.dashboard(dict(company=co, view="messages"))["total"] >= 1
            row = api.detail(co, uid)
            with patch.object(
                api.cases,
                "candidates",
                return_value=[dict(value=frappe.session.user, label="测试")],
            ):
                name = api.act(
                    co,
                    uid,
                    row["version"],
                    "下发整改",
                    "请核查",
                    frappe.session.user,
                    api.today(),
                )
            f = frappe.get_doc(c.FINDING, name)
            assert f.finding_key == "TJW-" + uid
            out = io.BytesIO()
            Image.new("RGB", (40, 40), "orange").save(out, "JPEG")
            ph = api.alarm_input.save_file(
                "warnings-proof.jpg",
                out.getvalue(),
                c.FINDING,
                name,
                is_private=1,
                df="evidence",
            )
            f.reload()
            f.evidence = ph.file_url
            f.rectification = "已核对"
            f.save()
            assert api.cases.submit(f, "提交整改") == "待复核"
            row = api.detail(co, uid)
            with pytest.raises(frappe.PermissionError):
                api.act(co, uid, row["version"], "通过", "本人复核")
            initial = frappe.session.user
            try:
                frappe.set_user(usr)
                assert api.image(co, uid, row["version"])
                assert api.act(co, uid, row["version"], "通过", "已确认") == name
            finally:
                frappe.set_user(initial)
            assert api.detail(co, uid)["status"] == "已销项"
    finally:
        frappe.db.rollback(save_point="warnings_check")
