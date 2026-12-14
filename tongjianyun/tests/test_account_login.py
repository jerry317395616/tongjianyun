"""School login identifiers, opt-in contact methods and mail suppression."""
from unittest.mock import patch

import frappe
import pytest

from tongjianyun import account_login as login


def test_names_and_titles():
    assert login.base_name("张三") == "zhangsan"
    assert login.base_name("单老师") == "shanlaoshi"
    assert login.base_name("王会计") == "wangkuaiji"
    for name in ("杨娜", "123", "Administrator", "Guest", "一" * 60, "Liu_01"):
        value = login.base_name(name)
        assert login.FORMAT.fullmatch(value) and value not in login.RESERVED


def test_numbered_suggestions_with_truncation():
    with patch.object(login, "available", return_value=False), patch.object(
        frappe, "get_all", return_value=["zhangsan", "ZhangSan02", "a"*30+"02"]
    ):
        assert login.suggest("张三") == "zhangsan03"
        assert login.suggest("A" * 45) == "a" * 30 + "03"


def test_legacy_id_and_invalid_usernames():
    old = frappe._dict(name="demo@example.com", username="原有账号")
    assert login.resolve({}, "新姓名", old) == old.username
    assert login.resolve(dict(username=old.username), "新姓名", old) == old.username
    for value in ["01", "12345678901", "用户", "_no", "a@b", "a" * 33, "Guest", "Administrator"]:
        assert not login.available(login.normalize(value))


def test_internal_address_cannot_receive_mail():
    assert not login.internal("staff@example.com")
    queue = frappe._dict(recipients=[frappe._dict(recipient="Test <test" + login.INTERNAL + ">")])
    with pytest.raises(frappe.OutgoingEmailError):
        login.block_internal_mail(queue)
    frappe.clear_messages()


def test_requires_working_login_method_when_email_absent():
    with patch.object(login, "methods", return_value=dict(password=True, mobile=True, username=False)):
        with pytest.raises(frappe.ValidationError):
            login.stand_in("")
    frappe.clear_messages()
