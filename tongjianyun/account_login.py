"""Login names for school accounts. Authentication remains with the native User."""
import re
import secrets
import string
from urllib.parse import urlsplit

import frappe
from frappe.utils import cint, extract_email_id

from tongjianyun import account_policy as p

INTERNAL = "@accounts.tongjianyun.test"
RESERVED = {"administrator", "guest"}
FORMAT = re.compile(r"[a-z][a-z0-9_]{1,31}")
# ERPNext provides Unidecode. Resolve some common surname and title readings first.
SURNAMES = {"曾": "zeng", "单": "shan", "沈": "shen", "区": "ou", "仇": "qiu", "解": "xie",
            "查": "zha", "缪": "miao", "覃": "qin", "尉迟": "yuchi", "乐": "yue", "翟": "zhai"}


def internal(address):
    return bool(address) and address.strip().lower().endswith(INTERNAL)


def methods():
    return dict(username=bool(cint(frappe.get_system_settings("allow_login_using_user_name"))),
                mobile=bool(cint(frappe.get_system_settings("allow_login_using_mobile_number"))),
                password=not cint(frappe.get_system_settings("disable_user_pass_login")))


def base_name(name):
    from unidecode import unidecode

    text = name.strip().replace("会计", "kuaiji").replace("娜", "na")
    for surname, reading in SURNAMES.items():
        if text.startswith(surname):
            text = reading + text[len(surname):]
            break
    value = re.sub("[^a-z0-9_]", "", unidecode(text).lower())
    if len(value) < 2 or not value[0].isalpha() or value in RESERVED:
        value = "user" + value
    return value[:32]


def normalize(value):
    return value.strip().lower() if isinstance(value, str) else ""


def available(username, current=None):
    if not FORMAT.fullmatch(username) or username in RESERVED:
        return False
    filters = {"username": username}
    if current:
        filters["name"] = ["!=", current]
    return not frappe.db.exists("User", filters)


def suggest(name):
    base = base_name(name)
    if available(base):
        return base
    # One lookup also handles long names that must be truncated for numbering.
    taken = {u.lower() for u in frappe.get_all("User", {"username": ["like", base[:26] + "%"]}, pluck="username")}
    for index in range(2, 10000):
        suffix = f"{index:02d}"
        candidate = base[:32-len(suffix)] + suffix
        if candidate not in taken:
            return candidate
    frappe.throw("请另选用户名。")


def resolve(data, name, old):
    # Old API clients and seven-column imports may omit the new field.
    if "username" not in data:
        return old.username if old else suggest(name)
    if old and data["username"] == old.username and old.username:
        return old.username
    username = normalize(data["username"])
    p.require(FORMAT.fullmatch(username), "用户名须为 2 至 32 位，以英文字母开头，可含数字及下划线。")
    p.require(available(username, old.name if old else None), "用户名不可用，请换一个。")
    return username


@frappe.whitelist(methods=["POST"])
def preview(company: str, name: str = "", username: str = ""):
    p.authorize(company)
    p.require(len(name) <= 60 and len(username) <= 140, "请核对姓名或用户名。")
    if username:
        value = normalize(username)
        return dict(username=value, valid=bool(FORMAT.fullmatch(value)), available=available(value))
    return dict(username=suggest(name), available=True, valid=True) if name.strip() else {}


@frappe.whitelist(methods=["POST"])
def employee_contact(company: str, employee: str):
    p.authorize(company)
    p.require(frappe.db.exists("DocType", "Employee"), denied=True)
    emp = frappe.db.get_value("Employee", {
        "company": company, "name": employee, "user_id": ["is", "not set"], "status": "Active",
    }, ["employee_name", "cell_number", "company_email"], as_dict=True)
    p.require(emp, "请重新选择本园尚未绑定账号的在岗员工。", denied=True)
    return dict(name=emp.employee_name, phone=emp.cell_number or "", email=emp.company_email or "")


def stand_in(phone):
    login = methods()
    p.require(login["password"] and (login["username"] or (phone and login["mobile"])),
              "站点未启用可用的用户名或手机号登录方式，请填写真实邮箱。")
    address = "tjy-" + secrets.token_hex(16) + INTERNAL
    # The native mail builder excludes these recipients in To, CC and BCC.
    frappe.get_doc(dict(doctype="Email Unsubscribe", email=address, global_unsubscribe=1)).insert(ignore_permissions=True)
    return address


def block_internal_mail(doc, method=None):
    # Also cover manually inserted queues and accidental unsubscribe record removal.
    if any(internal(extract_email_id(row.recipient or "")) for row in (doc.recipients or [])):
        frappe.throw("该账号未设置真实邮箱，不能发送邮件。", frappe.OutgoingEmailError)


def check_user(doc, method=None):
    if not internal(doc.email):
        return
    if doc.is_new() or doc.has_value_changed("email"):
        p.require(doc.flags.tjy_internal_account, "内部地址仅由本园账号管理生成。", denied=True)
    if not cint(doc.enabled):
        doc.reset_password_key = ""
    doc.send_welcome_email = 0
    doc.flags.no_welcome_mail = True


def first_setup(doc):
    """Return only a same-site, one-time setup path. Never log the key."""
    ttl = cint(frappe.get_system_settings("reset_password_link_expiry_duration"))
    p.require(ttl > 0, "请先为站点设置密码重置链接有效期。")
    doc.validate_reset_password()
    url = urlsplit(doc._reset_password(send_email=False))
    return dict(path="/update-password?" + url.query, seconds=ttl)


def random_password():
    # Only used on explicit opt-out of the initial self-service setup.
    alphabet = string.ascii_letters + string.digits + "!%+_"
    return "".join(secrets.choice(alphabet) for _ in range(24))
