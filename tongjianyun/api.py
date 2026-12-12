import base64
import hashlib
import hmac
import json
import time

import frappe
from frappe import _

from tongjianyun.desktop_i18n import TONGJIANYUN, is_tongjianyun_only


def _require_login():
	if frappe.session.user == "Guest":
		frappe.throw(_("请先登录"), frappe.AuthenticationError)
	return frappe.session.user


_CODEX_PROJECT_ISSUER = "child.myyr.top"
_CODEX_PROJECT_AUDIENCE = "codex-project.myyr.top"
_CODEX_PROJECT_WS_URL = "wss://codex-project.myyr.top"
_CODEX_PROJECT_ROLES = {"Administrator", "System Manager", "I-ONE Agent Manager"}


def _base64url(value):
	return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _codex_project_jwt(user):
	secret = str(frappe.conf.get("codex_project_ws_secret") or "").strip()
	if len(secret) < 32:
		frappe.throw(_("项目 Codex 尚未完成服务端配置。"), frappe.ValidationError)
	now = int(time.time())
	header = _base64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
	payload = _base64url(
		json.dumps(
			{
				"iss": _CODEX_PROJECT_ISSUER,
				"aud": _CODEX_PROJECT_AUDIENCE,
				"sub": user,
				"scope": ["project:write"],
				"iat": now,
				"exp": now + 600,
			},
			separators=(",", ":"),
		).encode()
	)
	signing_input = f"{header}.{payload}".encode("ascii")
	signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
	return f"{header}.{payload}.{_base64url(signature)}", now + 600


@frappe.whitelist()
def get_codex_project_token():
	user = _require_login()
	if not _CODEX_PROJECT_ROLES.intersection(set(frappe.get_roles(user))):
		frappe.throw(_("您没有项目 Codex 的权限。"), frappe.PermissionError)
	token, expires_at = _codex_project_jwt(user)
	return {
		"token": token,
		"expires_at": expires_at,
		"user": user,
		"ws_url": _CODEX_PROJECT_WS_URL,
		"project": "/home/zyd/frappe/native-bench",
	}


def _call_permission(method_path):
	if not method_path:
		return True
	try:
		return bool(frappe.get_attr(method_path)())
	except Exception:
		return False


def _app_category(app_name):
	return {
		"erpnext": "经营管理",
		"crm": "经营管理",
		"lending": "经营管理",
		"hrms": "组织发展",
		"lms": "组织发展",
		"helpdesk": "服务协作",
		"gameplan": "服务协作",
		"drive": "服务协作",
		"insights": "数据分析",
		"builder": "建设工具",
		"frappe": "系统管理",
		"tongjianyun": "童健云",
	}.get(app_name, "其他")


@frappe.whitelist()
def has_app_permission():
	return frappe.session.user != "Guest" and "System Manager" in frappe.get_roles()


@frappe.whitelist()
def get_app_registry():
	_require_login()
	installed = set(frappe.get_installed_apps())
	if is_tongjianyun_only():
		installed.intersection_update({TONGJIANYUN})
	result = []
	for item in frappe.get_hooks("add_to_apps_screen", default=[]):
		app_name = item.get("name")
		if not app_name or app_name not in installed or not _call_permission(item.get("has_permission")):
			continue
		result.append(
			{
				"name": app_name,
				"title": item.get("title") or app_name,
				"route": item.get("route") or "/app",
				"logo": item.get("logo"),
				"category": _app_category(app_name),
				"sequence": item.get("sequence_id", 999),
			}
		)
	return sorted(result, key=lambda app: (app["category"], app["sequence"], app["title"]))
