"""First-run setup for the app's native Flow agents. Credentials live only in Flow Provider."""

import frappe
import requests

from tongjianyun import native_flow
from tongjianyun.canteen_ops.flow_assistant import MODEL_ID, PROVIDER

ENDPOINT = "https://api.deepseek.com"


def _manager():
    if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        return False
    return all(frappe.has_permission(dt, "create") for dt in ("Flow Provider", "Flow Model", "Flow Agent"))


def _mode():
    if not frappe.db.exists("DocType", "Flow Provider"):
        return None
    if not frappe.db.exists("Flow Provider", PROVIDER):
        return "new"
    enabled, url = frappe.db.get_value("Flow Provider", PROVIDER, ["enabled", "base_url"])
    if not enabled or (url or "").rstrip("/") != ENDPOINT:
        return "provider"
    if not frappe.db.exists("Flow Model", native_flow.MODEL) or any(
        not frappe.db.exists("Flow Agent", name) for name in (native_flow.AGENT, native_flow.PORTAL)
    ):
        return "reuse"
    return None


def boot(bootinfo):
    if not (frappe.flags.in_install or frappe.flags.in_migrate) and _manager():
        mode = _mode()
        if mode:
            bootinfo["tjy_flow_setup"] = mode


def _validate_key(key):
    """Only check the provider's model list. Never send a prompt or log a provider response."""
    if not isinstance(key, str) or not key.isascii() or not key.isprintable() or not 8 <= len(key) <= 512:
        return "请检查 DeepSeek API Key。"
    try:
        response = requests.get(
            ENDPOINT + "/models",
            headers={"Authorization": "Bearer " + key},
            timeout=(5, 12),
            allow_redirects=False,
        )
        if response.status_code in (401, 403):
            return "DeepSeek 未接受此密钥，请检查密钥及服务权限。"
        if response.status_code != 200:
            return "暂时无法验证 DeepSeek 服务，请稍后再试。"
        models = response.json().get("data")
        if not isinstance(models, list) or not any(
            isinstance(row, dict) and row.get("id") == MODEL_ID.split("/", 1)[1] for row in models
        ):
            return "该密钥未返回童健云所需的 DeepSeek 模型，请核对模型可用范围。"
    except (requests.RequestException, ValueError, AttributeError):
        return "未能获取 DeepSeek 模型列表，请检查网络后重试。"


@frappe.whitelist(methods=["POST"])
def configure(password=None):
    """Set up an empty site or reuse an existing official provider without changing it."""
    if not _manager():
        frappe.throw("仅站点系统管理员可以配置 Flow。", frappe.PermissionError)
    mode = _mode()
    if mode == "new":
        key = password.strip() if isinstance(password, str) else ""
    elif mode == "reuse" and not password:
        provider = frappe.get_doc("Flow Provider", PROVIDER)
        provider.check_permission("write")
        key = provider.get_password("api_key", raise_exception=False)
    else:
        frappe.throw("Flow 配置已存在或已变更，请刷新后在服务商档案中核对。")
    problem = _validate_key(key)
    if problem:
        return {"ready": False, "problem": problem}

    # Leave the entire setup in one Frappe request transaction, including derived roles.
    if mode == "new":
        frappe.get_doc(
            dict(doctype="Flow Provider", provider=PROVIDER, enabled=1, base_url=ENDPOINT, api_key=key)
        ).insert()
    native_flow.sync_installed()
    if not frappe.db.exists("Flow Model", dict(name=native_flow.MODEL, enabled=1)) or not all(
        frappe.db.exists("Flow Agent", dict(name=name, model=native_flow.MODEL, enabled=1, public=0))
        for name in (native_flow.AGENT, native_flow.PORTAL)
    ):
        frappe.throw("童健云业务模型或助手未启用，请核对原有配置。")
    return {"ready": True}
