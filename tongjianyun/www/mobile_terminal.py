"""The phone has a separate, online-only page outside the offline worker's scope."""

from urllib.parse import urlencode

import frappe
from tongjianyun.tongjianyun_mobile.web import url

no_cache = 1
sitemap = 0


def get_context(context):
    if frappe.session.user == "Guest":
        params = {
            key: frappe.form_dict.get(key, "")[:140]
            for key in ("site", "company", "mode")
            if isinstance(frappe.form_dict.get(key), str)
        }
        frappe.local.flags.redirect_location = "/login?" + urlencode(
            {"redirect-to": "/mobile_terminal?" + urlencode(params)}
        )
        raise frappe.Redirect(302)
    context.update(
        dict(
            title="手机采集终端",
            no_cache=1,
            show_sidebar=False,
            terminal_css=url("terminal.css"),
            camera_js=url("camera.js"),
            terminal_js=url("terminal.js"),
        )
    )
