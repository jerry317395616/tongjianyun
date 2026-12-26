"""Synthetic onboarding cases. No provider calls, users, activation messages or employee writes."""

from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun.tongjianyun_integrations import provisioning as q


class ProvisioningTests(TestCase):
    def setUp(self):
        self.entry = dict(key="a", name="李老师", title="班主任", departments=["2"], reason="未找到匹配")
        self.ctx = frappe._dict(
            company="园", caps=frappe._dict(hire=True), row=frappe._dict(revision="r", active_run=None),
            ids={"a":"uid"}, directory={"a":self.entry}, employees={}, local={}, members={}, by_name={}, by_phone={},
            bindings={}, snap={"people":{"uid":self.entry}}, pref={}, used=set(), depts={"D":"教学部"},
            genders=["Female"], options={"sites":{"S":"园食堂"}, "classes":{"B":"大班"}, "warehouses":{"W":"仓库"}},
            setup=True, methods={"password":True,"username":True}, outgoing=False, names={"李老师":1},
        )
        self.change = dict(key="a", action="create", confirmed=True, username="lilaoshi", role=q.roles.TEACHER,
                           classes=["B"], dept="D", birth="1992-05-02", joined="2018-03-01", gender="Female")
        for name, value in (("exists",True), ("get_value","v")):
            m = patch.object(frappe.db,name,return_value=value)
            m.start()
            self.addCleanup(m.stop)
        for m in (patch.object(q.login,"available",return_value=True),
                  patch.object(q.login,"methods",return_value=self.ctx.methods),
                  patch.object(frappe,"get_system_settings",side_effect=lambda key:
                               600 if key == "reset_password_link_expiry_duration" else "Asia/Shanghai"),
                  patch.object(q,"_load",return_value=self.ctx)):
            m.start()
            self.addCleanup(m.stop)

    def prepare(self, **overrides):
        return q._prepare(self.ctx, self.entry, self.change | overrides, "setup")

    def test_preview_never_creates_an_employee_or_user(self):
        with patch.object(q.org,"staffing") as hire, patch.object(q.accounts,"create_account") as user:
            self.assertEqual(q.preview("园","r",[self.change]), {"ready":["a"],"errors":[]})
            for change in (dict(confirmed=False),dict(classes=[]),dict(classes=["other"]),
                           dict(role=q.roles.ADMIN),dict(role=q.roles.DIRECTOR),dict(role=q.roles.SUPPLIER),
                           dict(role=q.roles.STOCK,sites=["S"]),dict(role=q.roles.HEALTH),
                           dict(birth=""),dict(dept="外园")):
                with self.assertRaises(q.Incomplete):
                    self.prepare(**change)
            self.assertEqual(self.prepare(role=q.roles.STOCK,sites=["S"],warehouses=["W"])["account"]["sites"],["S"])
            hire.assert_not_called()
            user.assert_not_called()

    def test_stale_and_incomplete_batches_refuse_before_writing(self):
        with (patch.object(q.accounts,"create_account") as create, patch.object(q.org,"staffing") as hire):
            with self.assertRaises(frappe.ValidationError):
                q.preview("园","old",[self.change])
            with self.assertRaises(frappe.ValidationError):
                q.apply("园","r",[self.change,self.change])
            self.assertEqual(len(q.preview("园","r",[self.change,self.change])["errors"]),1)
            self.ctx.pref={"skip":{"uid":"李老师"}}
            with self.assertRaises(q.Incomplete):
                self.prepare()
            create.assert_not_called()
            hire.assert_not_called()

    def test_suggest_only_normal_roles_and_honor_mapping(self):
        self.assertEqual(q._recommend("班主任",{}, {})[0],q.roles.TEACHER)
        self.assertFalse(q._recommend("校长",{"2":"后勤"},{"2":q.roles.KITCHEN})[0])
        self.assertEqual(q._recommend("",{"2":"后勤"},{"2":q.roles.KITCHEN})[0],q.roles.KITCHEN)
        self.assertFalse(q._recommend("",{"2":"后勤","3":"教学"},{"2":q.roles.KITCHEN,"3":q.roles.TEACHER})[0])
        with patch.object(q.login,"suggest",return_value="lilaoshi"),patch.object(q.login,"base_name",return_value="lilaoshi"):
            self.assertEqual(q._username("李老师",{"lilaoshi"}),"lilaoshi02")

    def test_preserve_existing_account_and_block_conflict(self):
        self.ctx.by_name={"李老师":{"member"}}
        self.ctx.members={"member":frappe._dict(enabled=True,version="v",limits=[])}
        with self.assertRaises(q.Incomplete):
            self.prepare()
        with patch.object(frappe.db,"exists",return_value=False):
            p=self.prepare(action="link",user="member",user_version="v")
            self.assertNotIn("account",p)
            self.ctx.members["member"].locked=True
            with self.assertRaises(q.Incomplete):
                self.prepare(action="link",user="member",user_version="v")
        self.entry["reason"]="档案信息冲突"
        with self.assertRaises(q.Incomplete):
            self.prepare()
        self.entry["absent"]=True
        self.assertEqual(q._state(self.ctx,self.entry,None)[0],"review")

    def test_create_reuses_assigned_role_only_and_records_binding(self):
        with (patch.object(q.org,"staffing",return_value="E") as hire,
              patch.object(q.accounts,"create_account",return_value={"username":"lilaoshi","delivery":"setup"}) as new,
              patch.object(q,"_attach") as attach, patch.object(q.dd,"_write") as save,
              patch.object(q.policy,"audit"),patch.object(q.dd,"_audit")):
            result=q.apply("园","r",[self.change])
            self.assertEqual(result[0]["employee"],"E")
            self.assertEqual(self.ctx.bindings["uid"]["employee"],"E")
            hire.assert_called_once()
            self.assertEqual(new.call_args.args[1]["roles"],[q.roles.TEACHER])
            self.assertEqual(new.call_args.args[2],"setup")
            attach.assert_called_once()
            save.assert_called_once()

    def test_identity_association_does_not_save_user_or_copy_personal_fields(self):
        emp=Mock(company="园",status="Active",user_id=None,modified="v",company_email=None)
        with (patch.object(frappe,"get_doc",return_value=emp),patch.object(frappe.db,"exists",return_value=False),
              patch.object(frappe.db,"set_value") as write,patch.object(q.policy,"audit"),
              patch.object(frappe,"clear_document_cache"),patch.object(frappe,"clear_cache")):
            q._attach("园","E","U","v")
            write.assert_called_once_with("Employee","E","user_id","U")
            emp.save.assert_not_called()
            emp.validate_user_access.assert_called_once()
            with self.assertRaises(frappe.ValidationError):
                q._attach("外园","E","U","v")

    def test_read_gate_requires_both_account_and_integration_rights(self):
        with (patch.object(q.policy,"authorize"),patch.object(q.dd.access,"scope",return_value=(False,["园"])),
              patch.object(q.dd,"_row") as read):
            with self.assertRaises(frappe.PermissionError):
                q._context("园")
            read.assert_not_called()

    def test_teacher_account_without_fabricating_hr_or_loosening_scope(self):
        options = dict(later=True, gender="", joined="", birth="", dept="")
        with (patch.object(q.org, "staffing") as hire, patch.object(q, "_attach") as attach,
              patch.object(q.accounts, "create_account", return_value={"username": "lilaoshi"}) as create,
              patch.object(q.dd, "_write") as write, patch.object(q.dd, "_audit"), patch.object(q.policy, "audit")):
            for case in [{"role": q.roles.OFFICE}, {"classes": []}, {"classes": ["other"]},
                         {"dept": "other"}, {"confirmed": False}, {"sites": ["S"]}]:
                with self.assertRaises(q.Incomplete):
                    self.prepare(**(options | case))
            self.ctx.names["李老师"] = 2
            with self.assertRaises(q.Incomplete):
                self.prepare(**options)
            self.ctx.names["李老师"] = 1
            result = q.apply("园", "r", [self.change | options])
            self.assertTrue(result[0]["deferred"])
            self.assertEqual(self.ctx.pref["deferred"]["uid"], dict(user="v", name="李老师", dept=""))
            self.assertFalse(self.ctx.bindings)
            self.assertEqual(create.call_args.args[1]["classes"], ["B"])
            self.assertNotIn("birth", create.call_args.args[1])
            hire.assert_not_called()
            attach.assert_not_called()
            write.assert_called_once()
            with self.assertRaises(q.Incomplete):
                self.prepare(**options)

    def test_complete_pending_only_for_original_active_teacher(self):
        self.ctx.pref["deferred"] = {"uid": dict(user="old", name="李老师", dept="D")}
        original = frappe._dict(enabled=1, roles=[q.roles.TEACHER], first_name="李老师", classes=["B"],
                                limits=[], username="lilaoshi", version="v")
        self.ctx.members = {"old": original, "new": original.copy()}
        self.ctx.by_name = {"李老师": {"old", "new"}}
        with (patch.object(frappe.db, "exists", return_value=False), patch.object(q.dd, "_write"),
              patch.object(q.dd, "_audit"), patch.object(q.policy, "audit"), patch.object(q, "_attach") as attach,
              patch.object(q.accounts, "_target", return_value=(None, original)),
              patch.object(q.org, "staffing", return_value="E"), patch.object(q.accounts, "create_account") as create):
            self.assertEqual(q._state(self.ctx, self.entry, None)[0], "deferred")
            with self.assertRaises(q.Incomplete):
                self.prepare(action="link", user="new", user_version="v")
            original.classes = ["disabled"]
            with self.assertRaises(q.Incomplete):
                self.prepare(action="link", user="old", user_version="v")
            original.classes = ["B"]
            q.apply("园","r",[self.change | dict(action="link", user="old", user_version="v")])
            create.assert_not_called()
            attach.assert_called_once_with("园", "E", "old", "v")
            self.assertFalse(self.ctx.pref["deferred"])
            self.assertEqual(self.ctx.bindings["uid"]["employee"], "E")

    def test_explicit_school_verification_and_enrichment_are_separate_from_creation(self):
        self.ctx.row.root_title = "来源校"
        self.ctx.row.root_id = "1"
        with (patch.object(q.dd.dingtalk, "Client") as client, patch.object(q.dd, "_credentials"),
              patch.object(q.dd, "_row", return_value=self.ctx.row),
              patch("tongjianyun.tongjianyun_integrations.teacher_fields.read_fields") as read,
              patch.object(q.dd, "_write") as write):
            for call in [lambda: q.preview("园", "r", [self.change]), lambda: q.apply("园", "r", [self.change]),
                         lambda: q.read_profiles("园","r",["a"]), lambda: q.read_profiles("园","r",["bad"],"园")]:
                with self.assertRaises(frappe.ValidationError):
                    call()
            client.assert_not_called()
            client.return_value._root.return_value = "来源校"
            read.return_value = dict(directory="ok", roster="denied", values={
                "uid": {"joined":"2020-10-01","mobile":"not-public"}, "other":{"gender":"Female"}})
            res = q.read_profiles("园","r",["a"],"园")
            self.assertEqual(res["profiles"], {"a":{"source":"钉钉","values":{"joined":"2020-10-01"}}})
            self.assertEqual(res["roster"], "denied")
            self.ctx.caps.hire = False
            with self.assertRaises(frappe.PermissionError):
                q.read_profiles("园","r",["a"],"园")
            write.assert_not_called()

    def test_progress_does_not_store_confirmation_or_secret(self):
        with patch.object(q, "_store") as save:
            self.assertEqual(q.progress("园","r",changes=[self.change | {"password":"test","user":"ignore"}]),1)
            record = save.call_args.args[1]["a"]
            self.assertEqual(record["classes"], ["B"])
            self.assertFalse(set(record) & {"password","user","confirmed"})
            self.ctx.caps.hire = False
            with self.assertRaises(frappe.PermissionError):
                q.progress("园","r",changes=[self.change])

    def test_adviser_suggestion_is_limited_to_the_matched_current_school_year(self):
        from tongjianyun.tongjianyun_integrations import school_sync

        def group(target, name="李老师", adviser=True):
            return dict(target=target, teachers={"uid": dict(name=name, adviser=adviser)})

        years = {"2026-09-01": dict(end="2027-07-31", links={
            "1": group("B"), "2": group("B"), "3": group("C", adviser=False),
            "4": group("D", name="另一个人"), "5": group("停用班"),
        }), "2025-09-01": dict(end="2026-07-31", links={"6": group("D")})}
        with (patch.object(school_sync, "_config", return_value=dict(years=years)),
              patch.object(school_sync, "today", return_value="2026-12-26")):
            hints, advisers = school_sync.class_suggestions(self.ctx.row, self.ctx.snap, {"B", "C", "D"},
                                                            with_advisers=True)
            self.assertEqual(hints, {"uid":["B","C"]})
            self.assertEqual(advisers, {"uid":["B"]})
