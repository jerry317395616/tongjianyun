"""Offline contract tests. No employee, profile, or token is loaded from a site."""

import json
import unittest
from unittest.mock import patch

from tongjianyun.tongjianyun_integrations import dingtalk as dt, teacher_fields as tf


def _page(*people, more=False, cursor=None):
    return dict(list=list(people), has_more=more, next_cursor=cursor)


def _field(code, value, label=None):
    return dict(field_code=code, field_value_list=[dict(value=value, label=label)])


class TeacherFieldsTest(unittest.TestCase):
    def setUp(self):
        for module in (tf, dt):
            mock = patch.object(module, "sleep")
            self.addCleanup(mock.stop)
            mock.start()
        transport = patch.object(dt, "_post")
        self.addCleanup(transport.stop)
        self.post = transport.start()
        self.post.return_value = "test"
        self.client = dt.Client("test", "test", "1")
        self.post.reset_mock()

    def read(self, ids=("u1",), agent_id="12", departments=None):
        return tf.read_fields(
            self.client,
            ids,
            agent_id=agent_id,
            departments=departments or {uid: ["3"] for uid in ids},
            names={uid: "同名" for uid in ids},
        )

    def test_only_verified_ids_and_allowed_fields_leave_transport(self):
        self.post.side_effect = [
            _page(
                dict(userid="outside", name="同名", email="elsewhere@example.org"),
                dict(
                    userid="u1", name="同名", hired_date=1577808000000, mobile="private"
                ),
                more=True,
                cursor=101,
            ),
            _page(dict(userid="u2", name="同名", org_email="Test@EXAMPLE.ORG")),
            [
                dict(
                    userid="u1",
                    field_data_list=[
                        _field("sys02-birthTime", "1996-02-29"),
                        _field("sys02-sexType", "9", "女"),
                        _field("sys02-certNo", "private"),
                        _field("sys00-email", "first@example.org"),
                    ],
                ),
                dict(
                    userid="u2",
                    field_data_list=[_field("sys00-confirmJoinTime", "2019-06-01")],
                ),
            ],
        ]
        data = self.read(("u1", "u2"), departments={"u1": ["2", "3"], "u2": ["3"]})
        self.assertEqual(
            data,
            dict(
                directory="ok",
                roster="ok",
                values={
                    "u1": dict(
                        gender="Female",
                        birth="1996-02-29",
                        joined="2020-01-01",
                        email="first@example.org",
                    ),
                    "u2": dict(joined="2019-06-01", email="test@example.org"),
                },
            ),
        )
        first, second, hr = self.post.call_args_list
        self.assertEqual(first.args[1]["dept_id"], 3)
        self.assertEqual(second.args[1]["cursor"], 101)
        self.assertTrue(hr.args[0].endswith("/employee/v2/list"))
        self.assertEqual(hr.args[1]["agentid"], 12)
        self.assertEqual(hr.args[1]["userid_list"], "u1,u2")
        self.assertEqual(
            set(hr.args[1]["field_filter_list"].split(",")),
            {
                "sys02-birthTime",
                "sys02-sexType",
                "sys00-confirmJoinTime",
                "sys00-email",
            },
        )

    def test_changed_identity_and_moved_staff_are_not_queried(self):
        self.post.side_effect = [
            _page(
                dict(userid="u1", name="已变化", email="renamed@example.org"),
                dict(userid="u2", name="同名"),
            ),
            [dict(userid="u2", field_data_list=[_field("sys02-sexType", "男")])],
        ]
        data = self.read(("u1", "u2", "u3"))
        self.assertEqual(self.post.call_args.args[1]["userid_list"], "u2")
        self.assertEqual(
            data,
            dict(directory="error", roster="ok", values={"u2": {"gender": "Male"}}),
        )

    def test_unknown_enums_masked_dates_and_conflicts_require_review(self):
        self.post.side_effect = [
            _page(
                dict(
                    userid="u1",
                    name="同名",
                    email="a***@example.org",
                    hired_date=1577808000000,
                )
            ),
            [
                dict(
                    userid="u1",
                    field_data_list=[
                        _field("sys02-sexType", "7"),
                        _field("sys02-birthTime", "2001-02-29"),
                        _field("sys00-confirmJoinTime", "2020-01-20"),
                    ],
                )
            ],
        ]
        self.assertEqual(self.read(), dict(directory="ok", roster="ok", values={}))

    def test_roster_failure_does_not_drop_directory_values_or_retry(self):
        for code, status in [
            ("60011", "denied"),
            ("400020", "denied"),
            ("60020", "error"),
        ]:
            self.post.reset_mock()
            self.post.side_effect = [
                _page(dict(userid="u1", name="同名", email="a@example.org")),
                dt.DirectoryError(f"钉钉接口返回错误码 {code}，private"),
            ]
            response = self.read()
            self.assertEqual(
                response,
                dict(
                    roster=status,
                    directory="ok",
                    values={"u1": {"email": "a@example.org"}},
                ),
            )
            self.assertEqual(self.post.call_count, 2)

    def test_refuse_ambiguous_or_out_of_scope_roster(self):
        own = dict(userid="u1", field_data_list=[_field("sys02-sexType", "女")])
        for bad in ([own, own], [own, dict(userid="outside")], {}, [None]):
            self.post.side_effect = [_page(dict(userid="u1", name="同名")), bad]
            self.assertEqual(
                self.read(), dict(roster="error", directory="ok", values={})
            )

    def test_all_fifty_in_two_calls(self):
        ids = [str(n) for n in range(50)]
        self.post.side_effect = [
            _page(*(dict(userid=uid, name="同名") for uid in ids)),
            [],
        ]
        self.assertEqual(
            self.read(ids), dict(roster="unavailable", directory="ok", values={})
        )
        self.assertEqual(self.post.call_count, 2)

    def test_single_detail_without_department_refuses_wrong_user(self):
        self.post.return_value = dict(userid="other", email="other@example.org")
        self.assertEqual(
            tf.read_fields(self.client, ["u1"]),
            dict(directory="error", roster="unavailable", values={}),
        )
        self.assertEqual(self.post.call_count, 1)

    def test_untrusted_or_empty_selection_cannot_start_a_request(self):
        for bad in [["a,b"], ["a", "a"], list(map(str, range(51))), [""]]:
            with self.assertRaises(dt.DirectoryError):
                self.read(bad)
        self.assertEqual(self.read([])["values"], {})
        self.post.assert_not_called()

    def test_denied_directory_and_expired_request_do_not_send_personnel_ids(self):
        self.post.side_effect = dt.DirectoryError("钉钉接口返回错误码 50002，private")
        self.assertEqual(
            self.read(), dict(directory="denied", roster="unavailable", values={})
        )
        self.client.deadline = 0
        self.assertEqual(
            self.read(), dict(directory="error", roster="unavailable", values={})
        )
        self.assertEqual(self.post.call_count, 1)

    def test_pagination_budget_and_cycle(self):
        for cursors in ([0], range(1, 20)):
            self.post.reset_mock()
            self.post.side_effect = [_page(more=True, cursor=n) for n in cursors]
            self.assertEqual(self.read()["directory"], "error")
            self.assertEqual(self.post.call_count, min(len(cursors), 12))

    def test_internal_app_without_agent_id_uses_legacy_subset(self):
        self.post.side_effect = [
            _page(dict(userid="u1", name="同名")),
            [
                dict(
                    userid="u1",
                    field_list=[dict(field_code="hrm-sys02-sexType", value="男")],
                )
            ],
        ]
        self.assertEqual(self.read(agent_id="")["values"], {"u1": {"gender": "Male"}})
        url, params, _ = self.post.call_args.args
        self.assertTrue(url.endswith("/employee/list"))
        self.assertEqual(json.loads(params["userid_list"]), ["u1"])
        self.assertEqual(len(json.loads(params["field_filter_list"])), 4)
